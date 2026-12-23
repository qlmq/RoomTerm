"""The open windows: what they share, and saving and restoring them together."""

from __future__ import annotations

import sys
import time
from dataclasses import replace
from pathlib import Path

import PySide6QtAds as ads
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from roomterm import clicks, elevation, settings, shortcuts, theme
from roomterm.appearance import Appearance, load_appearance
from roomterm.claude_sessions import find_sessions
from roomterm.i18n import tr
from roomterm.main_window import MainWindow
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.session_library import EXIT, NAMED, REGULAR, WINDOW_CLOSED, KeptSession, SessionLibrary
from roomterm.session_store import SavedWindow, load_session, save_session
from roomterm.terminal_widget import TerminalWidget

SPARE_DELAY_MS = 500
AUTOSAVE_MS = 30_000
HISTORY_MS = 15 * 60_000
# Windows closed this shortly before the last one were closed together with it, as by
# "Close all windows" in the taskbar or when Windows shuts down.
CLOSED_TOGETHER_S = 3


class WindowManager(QObject):
    last_window_closed = Signal()

    def __init__(
        self,
        profiles: ProfileSet,
        session_path: Path | None = None,
        is_elevated: bool = False,
    ) -> None:
        """`session_path` is where the windows are kept; None disables saving. The
        session manager's sessions are in the folder `sessions` next to it.
        `is_elevated` marks the windows as those of the administrator."""
        super().__init__()
        self.profiles = profiles
        self.is_elevated = is_elevated
        self.windows: list[MainWindow] = []  # The one used last comes last.
        # Read by main() once the app has quit.
        self.restart_requested = False
        self.last_states: list[SavedWindow] = []
        self._session_path = session_path
        self.library = SessionLibrary(session_path.with_name("sessions")) if session_path else None
        self._saved: list[SavedWindow] | None = None
        self._just_closed: list[tuple[float, SavedWindow]] = []
        self._quitting = False
        _configure_docking()
        self.shortcuts = shortcuts.load()
        self.clicks = clicks.load()
        # The next pane's terminal, made in advance: that can take longer than starting
        # the shell. Not right away, to leave the computer to the pane just opened.
        self._spare: TerminalWidget | None = None
        self._spare_timer = QTimer(self, singleShot=True, interval=SPARE_DELAY_MS)
        self._spare_timer.timeout.connect(self._load_spare)
        self._autosave_timer = QTimer(self, interval=AUTOSAVE_MS)
        self._autosave_timer.timeout.connect(self.autosave)
        self._autosave_timer.start()
        self._history_timer = QTimer(self, interval=HISTORY_MS)
        self._history_timer.timeout.connect(lambda: self._keep(REGULAR, self.states()))
        self._history_timer.start()
        self._shown_style: tuple | None = None
        self.show_appearance(load_appearance())

    def create_window(self) -> MainWindow:
        """An empty window, not shown yet."""
        window = MainWindow(self)
        self.windows.append(window)
        return window

    def open_window(self, profile: ShellProfile | None = None) -> None:
        """Show a new window with a pane, in front of all others."""
        if dialog := QApplication.activeModalWidget():
            dialog.activateWindow()  # It would block the new window too.
            return
        window = self.create_window()
        window.add_pane(ads.CenterDockWidgetArea, profile)
        window.show()
        self.bring_to_front(window)

    def open_elevated(self, window: MainWindow, profile: ShellProfile) -> None:
        """Open the shell as administrator, in a new window."""
        self._start_elevated(window, elevation.Request(shell=profile.name))

    def reopen_elevated(self, window: MainWindow) -> None:
        """Replace the window by one of the administrator with the same panes. It stays
        until that asks for it (`hand_over`), or if the user declines."""
        question = tr("Claude Code is still working in: {panes}\n"
                      "Reopening interrupts it. Reopen anyway?")  # fmt: skip
        if not self._may_interrupt_claude([window], question):
            return
        state, = self._states([window])
        state = replace(state, session=None, slot=0, name=window.shown_name)
        self._start_elevated(
            window, elevation.Request(windows=[state], replaces=int(window.winId()))
        )

    @staticmethod
    def _start_elevated(window: MainWindow, request: elevation.Request) -> None:
        try:
            elevation.start(request, int(window.winId()))
        except OSError as error:
            message = tr("RoomTerm could not be started as administrator:\n{error}")
            QMessageBox.warning(window, "RoomTerm", message.format(error=error))

    def hand_over(self, window: MainWindow) -> None:
        """Close the window: the elevated process is ready to open its panes."""
        if QApplication.activeModalWidget():
            return  # Its process gives up then.
        elevation.allow_foreground()
        window.is_handed_over = True
        window.close()

    @staticmethod
    def bring_to_front(window: MainWindow) -> None:
        if window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()

    def restore(self) -> bool:
        """Reopen the saved windows, with new shells. False if none are saved."""
        self.reopen(load_session(self._session_path) if self._session_path else [])
        return bool(self.windows)

    def reopen(self, states: list[SavedWindow]) -> None:
        for state in states:
            if state.panes:
                self._reopen(state)

    def _reopen(self, state: SavedWindow) -> MainWindow:
        window = self.create_window()
        window.restore(state)
        session = self.library.get(state.session) if state.session else None
        if session and state.slot < len(session.windows):
            window.set_session(session.id, state.slot, session.name)
        window.show()
        return window

    def show_sessions(self, window: MainWindow) -> None:
        from roomterm.session_dialog import SessionDialog

        dialog = SessionDialog(window, self)
        dialog.exec()
        dialog.deleteLater()

    def open_session(self, session: KeptSession) -> None:
        """Open the session's windows. Those of a named one follow its changes, and
        come to the front if they are open already."""
        is_named = session.kind == NAMED
        opened = {w.slot: w for w in self.windows if is_named and w.session == session.id}
        running = self.running_conversations()
        for slot, state in enumerate(session.windows):
            window = opened.get(slot)
            if window is None:
                panes = [
                    replace(pane, command=None) if pane.command in running else pane
                    for pane in state.panes
                ]
                link = session.id if is_named else None
                window = self._reopen(replace(state, panes=panes, session=link, slot=slot))
            self.bring_to_front(window)

    def running_conversations(self) -> set[str]:
        """The commands that must not be typed again: each would run a conversation
        twice."""
        running = {pane.command for state in self.states() for pane in state.panes}
        return running - {None, "claude"}

    def name_window(self, window: MainWindow, name: str) -> None:
        """Keep the window as a named session that follows its changes."""
        if session := self.library.add(NAMED, self._states([window]), name):
            window.set_session(session.id, 0, name)

    def rename_session(self, session_id: str, name: str) -> None:
        self.library.rename(session_id, name)
        for window in self.windows:
            if window.session == session_id:
                window.set_session(session_id, window.slot, name)

    def delete_session(self, session_id: str) -> None:
        self.library.delete(session_id)
        for window in self.windows:
            if window.session == session_id:
                window.set_session(None)

    def window_activated(self, window: MainWindow) -> None:
        if window in self.windows:
            self.windows.remove(window)
            self.windows.append(window)

    def window_closing(self, window: MainWindow) -> None:
        """Called while the window still has its panes."""
        if not self._quitting:
            now = time.monotonic()
            self._just_closed = [
                (closed, state)
                for closed, state in self._just_closed
                if now - closed < CLOSED_TOGETHER_S
            ]
            state, = self._states([window])
            self._update_named([state])
            is_last = self.windows == [window]
            if window.is_handed_over or not is_last:
                self._keep(WINDOW_CLOSED, [state])
            if window.is_handed_over:
                # Its conversations go on elsewhere: the next start must not run them too.
                panes = [replace(pane, command=None) for pane in state.panes]
                state = replace(state, panes=panes)
            self._just_closed.append((now, state))
            if is_last:
                together = [state for _, state in self._just_closed]
                self._save(together)
                if not window.is_handed_over:
                    self._keep(EXIT, together)
        self.windows.remove(window)
        if self.windows:
            window.deleteLater()
            return
        self._autosave_timer.stop()
        self._history_timer.stop()
        self._spare_timer.stop()
        if self._spare:
            self._spare.shutdown()
            self._spare.deleteLater()
            self._spare = None
        self.last_window_closed.emit()

    def quit(self, restart: bool = False) -> None:
        """Close all windows, to be reopened by the next start, or right away."""
        question = (
            tr("Claude Code is still working in: {panes}\n"
               "Restarting interrupts it. Restart anyway?")
            if restart else
            tr("Claude Code is still working in: {panes}\n"
               "Quitting interrupts it. Quit anyway?")
        )  # fmt: skip
        if not self._may_interrupt_claude(self.windows, question):
            return
        self.last_states = states = self.states()
        self._save(states)
        self._update_named(states)
        if not restart:  # That reopens the same windows right away.
            self._keep(EXIT, states)
        self._quitting = True
        self.restart_requested = restart
        for window in list(self.windows):
            window.close()

    def _may_interrupt_claude(self, windows: list[MainWindow], question: str) -> bool:
        """Ask the user if Claude Code is working in one of the windows."""
        busy = [
            dock.windowTitle()
            for window, dock in self.panes_with_busy_claude()
            if window in windows
        ]
        if not busy:
            return True
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            windows[-1], "RoomTerm", question.format(panes=", ".join(busy)),
            buttons.Yes | buttons.No, buttons.No,
        )  # fmt: skip
        return answer == buttons.Yes

    def autosave(self) -> None:
        """Save if anything changed, in case RoomTerm does not get to close normally."""
        if not self.windows or self._session_path is None:
            return
        states = self.states()
        if states != self._saved:
            self._update_named(states)
            try:
                save_session(self._session_path, states)
                self._saved = states
            except OSError as error:  # Tried again next time, and reported on closing.
                print(f"session not saved: {error}", file=sys.stderr)

    def _save(self, states: list[SavedWindow]) -> None:
        if self._session_path is None:
            return
        try:
            save_session(self._session_path, states)
        except OSError as error:
            message = tr("The layout could not be saved:\n{error}").format(error=error)
            QMessageBox.warning(self.windows[-1], "RoomTerm", message)

    def _keep(self, kind: str, states: list[SavedWindow]) -> None:
        if self.library is None:
            return
        try:
            self.library.add(kind, states)
        except OSError as error:
            print(f"session not kept: {error}", file=sys.stderr)

    def _update_named(self, states: list[SavedWindow]) -> None:
        for state in states:
            if self.library and state.session:
                try:
                    self.library.update_window(state.session, state.slot, state)
                except OSError as error:
                    print(f"named session not updated: {error}", file=sys.stderr)

    def states(self) -> list[SavedWindow]:
        """The current state of all windows, in the order of `windows`."""
        return self._states(self.windows)

    @staticmethod
    def _states(windows: list[MainWindow]) -> list[SavedWindow]:
        claude = find_sessions({pid for window in windows for pid in window.shells()})
        return [window.state(claude) for window in windows]

    def panes_with_busy_claude(self) -> list[tuple[MainWindow, ads.CDockWidget]]:
        shells = {
            pid: (window, dock)
            for window in self.windows
            for pid, dock in window.shells().items()
        }
        return [shells[pid] for pid, claude in find_sessions(shells).items() if claude.is_busy]

    def take_terminal(self) -> TerminalWidget:
        """A terminal for a new pane, made in advance if possible."""
        terminal = self._spare or TerminalWidget(self.appearance)
        self._spare = None
        self._spare_timer.start()
        return terminal

    def _load_spare(self) -> None:
        if self._spare is None:
            self._spare = TerminalWidget(self.appearance)

    def show_appearance(self, appearance: Appearance) -> None:
        self.appearance = appearance
        # Without the first, only the active tab would have the button.
        flags = ads.CDockManager.eConfigFlag
        for flag in (flags.AllTabsHaveCloseButton, flags.ActiveTabHasCloseButton):
            ads.CDockManager.setConfigFlag(flag, appearance.tabs.close_button != "never")
        if self._spare:
            self._spare.set_appearance(appearance)
        style = appearance.color_scheme, appearance.ui_font_family, appearance.ui_font_size
        if style != self._shown_style:
            self._shown_style = style
            theme.apply(QApplication.instance(), appearance)
        for window in self.windows:
            window.show_appearance(appearance)

    def apply_settings(self) -> None:
        default = settings.get(settings.DEFAULT_SHELL, "")
        profiles = replace(self.profiles, default=self.profiles.find(default))
        self.profiles = profiles.in_chosen_order()
        self.update_shell_buttons()
        self.clicks = clicks.load()
        self.shortcuts = shortcuts.load()
        for window in self.windows:
            window.show_shortcuts(self.shortcuts)
        self.show_appearance(load_appearance())

    def update_shell_buttons(self) -> None:
        for window in self.windows:
            window.update_shell_buttons()


def _configure_docking() -> None:
    flags = ads.CDockManager.eConfigFlag
    ads.CDockManager.setConfigFlags(ads.CDockManager.DefaultOpaqueConfig)
    for flag, enabled in (
        (flags.FocusHighlighting, True),
        (flags.DockAreaDynamicTabsMenuButtonVisibility, True),
        # Tabs already offer both: their close button, and dragging out.
        (flags.DockAreaHasCloseButton, False),
        (flags.DockAreaHasUndockButton, False),
    ):
        ads.CDockManager.setConfigFlag(flag, enabled)
