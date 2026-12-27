"""The open windows: what they share, and saving and restoring them together."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from pathlib import Path

import PySide6QtAds as ads
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication

from roomterm import (
    clicks,
    elevation,
    error_log,
    settings,
    shortcuts,
    theme,
    toolbar,
    virtual_desktops,
)
from roomterm.appearance import Appearance, load_appearance
from roomterm.claude_sessions import find_sessions, shells_with_claude
from roomterm.i18n import tr
from roomterm.main_window import MainWindow
from roomterm.messages import confirm, report
from roomterm.open_request import DEFAULT_PLACE, PLACES, OpenRequest
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.session_library import (
    EXIT,
    NAMED,
    REGULAR,
    WINDOW_CLOSED,
    KeptSession,
    SessionLibrary,
)
from roomterm.session_store import SavedWindow, load_session, save_session
from roomterm.terminal_widget import TerminalWidget

SPARE_DELAY_MS = 500
AUTOSAVE_MS = 30_000
HISTORY_MS = 15 * 60_000
CLAUDE_MS = 1000
WORKING_MS = 200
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
        self.is_windows_ending = False  # The user logs off or shuts down the computer.
        _configure_docking()
        self.shortcuts = shortcuts.load()
        self.clicks = clicks.load()
        self.toolbar = toolbar.load(profiles)
        # The next pane's terminal, made in advance: that can take longer than starting
        # the shell. Not right away, to leave the computer to the pane just opened.
        self._spare: TerminalWidget | None = None
        self._spare_timer = QTimer(self, singleShot=True, interval=SPARE_DELAY_MS)
        self._spare_timer.timeout.connect(self._load_spare)
        self._autosave_timer = QTimer(self, interval=AUTOSAVE_MS)
        self._autosave_timer.timeout.connect(self.autosave)
        self._autosave_timer.start()
        # When the user logs off. Qt then closes the windows, but gives up at a detached one.
        QApplication.instance().commitDataRequest.connect(self.autosave)
        self._claude_timer = QTimer(self, interval=CLAUDE_MS)
        self._claude_timer.timeout.connect(self.mark_claude)
        self._claude_timer.start()
        self.working_step = 0  # Of the icons that turn, all alike.
        self._working_timer = QTimer(self, interval=WORKING_MS)
        self._working_timer.timeout.connect(self._turn_working_icons)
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

    def open_request(self, request: OpenRequest | None) -> None:
        """Open what another start asks for: a pane in a folder, or without a request a
        window."""
        if request is None:
            self.open_window()
            return
        place = request.place or settings.get(settings.OPEN_FOLDER_IN, DEFAULT_PLACE)
        if place == "window" or place not in PLACES or not self.windows:
            self.open_window(folder=request.folder)
            return
        if dialog := QApplication.activeModalWidget():
            dialog.activateWindow()
            return
        window = self.windows[-1]
        self.bring_to_front(window)
        window.open_folder(request.folder, place)

    def open_window(self, profile: ShellProfile | None = None, folder: str | None = None) -> None:
        """Show a new window with a pane, in front of all others."""
        if dialog := QApplication.activeModalWidget():
            dialog.activateWindow()  # It would block the new window too.
            return
        window = self.create_window()
        window.add_pane(ads.CenterDockWidgetArea, profile, folder=folder)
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
        if not self._confirm(window, window.shells(), question):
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
            report(window, tr("RoomTerm could not be started as administrator:\n{error}"), error)

    def hand_over(self, window: MainWindow) -> None:
        """Close the window: the elevated process is ready to open its panes."""
        if QApplication.activeModalWidget():
            return  # Its process gives up then.
        elevation.allow_foreground()
        window.is_handed_over = True
        window.close()

    @staticmethod
    def _raise(window: MainWindow) -> None:
        if window.isMinimized():  # It may have been maximized before.
            window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.raise_()

    @classmethod
    def bring_to_front(cls, window: MainWindow) -> None:
        cls._raise(window)
        window.activateWindow()

    def restore(self) -> bool:
        """Reopen the saved windows, with new shells. False if none are saved."""
        self.reopen(load_session(self._session_path) if self._session_path else [])
        return bool(self.windows)

    def reopen(self, states: list[SavedWindow]) -> None:
        """Show the windows where they were, the one used last in front."""
        self._present([self._reopen(state) for state in states if state.panes])

    def _reopen(self, state: SavedWindow) -> MainWindow:
        window = self.create_window()
        session = self.library.get(state.session) if state.session else None
        if session and state.slot < len(session.windows):
            window.set_session(session.id, state.slot, session.name)
        with virtual_desktops.showing_on(int(window.winId()), state.desktop):
            window.restore(state)
            window.show()
        return window

    def _present(self, windows: list[MainWindow]) -> None:
        """Bring the windows to the front, the last one above the others."""
        # Activating a window switches to its virtual desktop. That is right only if all
        # are elsewhere, and then to the one used last.
        in_view = [window for window in windows if window.is_in_view] or windows[-1:]
        for window in windows:
            if window in in_view:
                self._raise(window)
            window.focus_restored(is_activated=window in in_view)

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
        windows = []
        for slot, state in enumerate(session.windows):
            window = opened.get(slot)
            if window is None:
                panes = [
                    replace(pane, command=None) if pane.command in running else pane
                    for pane in state.panes
                ]
                link = session.id if is_named else None
                window = self._reopen(replace(state, panes=panes, session=link, slot=slot))
            windows.append(window)
        self._present(windows)

    def running_conversations(self) -> set[str]:
        """The commands that must not be typed again: each would run a conversation
        twice."""
        running = {pane.command for state in self.states() for pane in state.panes}
        return running - {None, "claude"}

    def name_window(self, window: MainWindow, name: str) -> None:
        """Keep the window as a named session that follows its changes."""
        if session := self.library.add(NAMED, self._states([window]), name):
            window.set_session(session.id, 0, name)

    def save_all(self, name: str, replaced: KeptSession | None = None) -> KeptSession | None:
        """Keep all windows together as a named session, a new one or the one `replaced`.
        A window follows only one: what it belonged to before stays as it is now."""
        windows = [window for window in self.windows if window.terminals()]
        self._update_named(self._states(windows))
        for window in windows:
            own = self.library.get(window.session) if window.session else None
            if own and len(own.windows) == 1 and not (replaced and own.id == replaced.id):
                window.name = window.shown_name  # The user knows it by that name.
        states = self._states(windows)
        if replaced:
            session = self.library.replace_windows(replaced.id, states)
        else:
            session = self.library.add(NAMED, states, name)
        if session is None:
            return None
        for window in self.windows:
            if window in windows:
                window.set_session(session.id, windows.index(window), name)
            elif window.session == session.id:  # Empty now, and left out.
                window.set_session(None)
        return session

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

    def window_closing(self, window: MainWindow, now: float) -> None:
        """Called while the window still has its panes. `now` is when it was asked to
        close, by the monotonic clock: the user may have taken long to confirm."""
        if not self._quitting:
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
        self._claude_timer.stop()
        self._working_timer.stop()
        self._history_timer.stop()
        self._spare_timer.stop()
        if self._spare:
            self._spare.shutdown()
            self._spare.deleteLater()
            self._spare = None
        self.last_window_closed.emit()

    def quit(self, restart: bool = False) -> None:
        """Close all windows, to be reopened by the next start, or right away."""
        if not self._may_quit(restart):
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

    def _may_quit(self, restart: bool = False, always_ask: bool = False) -> bool:
        if not self.windows:
            return True
        if restart:
            question = tr("Claude Code is still working in: {panes}\n"
                          "Restarting interrupts it. Restart anyway?")  # fmt: skip
            always = tr("Restart RoomTerm? This ends the programs in all panes.")
        else:
            question = tr("Claude Code is still working in: {panes}\n"
                          "Quitting interrupts it. Quit anyway?")  # fmt: skip
            always = tr("Quit RoomTerm? This ends the programs in all panes.")
        setting = settings.CONFIRM_RESTART if restart else settings.CONFIRM_QUIT
        if not always_ask and not settings.get(setting, False):
            always = ""
        shells = {pid: dock for window in self.windows for pid, dock in window.shells().items()}
        return self._confirm(self.windows[-1], shells, question, always)

    def may_close(
        self,
        window: MainWindow,
        panes: Collection[ads.CDockWidget] | None = None,
        is_detached_window: bool = False,
    ) -> bool:
        """Whether to close the panes, which may be all of a detached window, or the whole
        window; asks the user if needed."""
        shells, always = window.shells(), ""
        if panes is not None:
            shells = {pid: dock for pid, dock in shells.items() if dock in panes}
            if (
                is_detached_window
                and not self.is_windows_ending
                and settings.get(settings.CONFIRM_CLOSE_DETACHED, False)
                and self._confirms_closing(len(panes))
            ):
                names = ", ".join(dock.windowTitle() for dock in panes)
                always = tr("Close the detached window with these panes: {panes}?\n"
                            "This ends their programs.").format(panes=names)  # fmt: skip
        elif self._quitting or window.is_handed_over or self.is_windows_ending:
            return True  # Already confirmed, or not to be held up.
        elif self.windows == [window]:
            return self._may_quit(always_ask=self._confirms_closing(len(window.terminals())))
        elif self._confirms_closing(len(window.terminals())):
            always = tr("Close this window? This ends the programs in its panes.")
        question = tr("Claude Code is still working in: {panes}\n"
                      "Closing interrupts it. Close anyway?")  # fmt: skip
        return self._confirm(window, shells, question, always)

    @staticmethod
    def _confirms_closing(panes: int) -> bool:
        """Whether to ask before closing a window with so many panes, even if Claude Code
        is not working."""
        if not settings.get(settings.CONFIRM_CLOSE, False):
            return False
        only_several = settings.get(settings.CONFIRM_CLOSE_ONLY_SEVERAL, False)
        return panes > (1 if only_several else 0)

    def _confirm(
        self,
        window: MainWindow,
        shells: dict[int, ads.CDockWidget],
        question: str,
        always: str = "",
    ) -> bool:
        """Ask the user the question if Claude Code is working in one of the shells, and
        otherwise the one to ask `always`, if any."""
        busy = [shells[pid] for pid, claude in find_sessions(shells).items() if claude.is_busy]
        if busy:
            question = question.format(panes=", ".join(dock.windowTitle() for dock in busy))
        elif not (question := always):
            return True
        if window.isMinimized():  # Closed from the taskbar.
            self.bring_to_front(window)
        return confirm(window, question)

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
                error_log.write(f"session not saved: {error}")

    def _save(self, states: list[SavedWindow]) -> None:
        if self._session_path is None:
            return
        try:
            save_session(self._session_path, states)
        except OSError as error:
            report(self.windows[-1], tr("The layout could not be saved:\n{error}"), error)

    def _keep(self, kind: str, states: list[SavedWindow]) -> None:
        if self.library is None:
            return
        try:
            self.library.add(kind, states)
        except OSError as error:
            error_log.write(f"session not kept: {error}")

    def _update_named(self, states: list[SavedWindow]) -> None:
        for state in states:
            if self.library and state.session:
                try:
                    self.library.update_window(state.session, state.slot, state)
                except OSError as error:
                    error_log.write(f"named session not updated: {error}")

    def states(self) -> list[SavedWindow]:
        """The current state of all windows, in the order of `windows`."""
        return self._states(list(self.windows))  # Asking Windows may activate another.

    @staticmethod
    def _states(windows: list[MainWindow]) -> list[SavedWindow]:
        claude = find_sessions({pid for window in windows for pid in window.shells()})
        return [window.state(claude) for window in windows]

    def mark_claude(self) -> None:
        """Show in the tabs where Claude Code is running now, and where it is working."""
        found = shells_with_claude({pid for window in self.windows for pid in window.shells()})
        for window in self.windows:
            window.mark_claude(found, self.working_step)
        if "busy" not in found.values():
            self._working_timer.stop()
        elif not self._working_timer.isActive():
            self._working_timer.start()

    def _turn_working_icons(self) -> None:
        self.working_step = (self.working_step + 1) % theme.WORKING_STEPS
        for window in self.windows:
            if not window.isMinimized():
                window.turn_working_icons(self.working_step)

    def panes_with_busy_claude(self) -> list[tuple[MainWindow, ads.CDockWidget]]:
        shells = {
            pid: (window, dock)
            for window in self.windows
            for pid, dock in window.shells().items()
        }
        return [shells[pid] for pid, claude in find_sessions(shells).items() if claude.is_busy]

    def take_terminal(self, appearance: Appearance) -> TerminalWidget:
        """A terminal for a new pane, made in advance if possible."""
        terminal = self._spare or TerminalWidget(appearance)
        if self._spare and appearance != self.appearance:  # In a window with its own colors.
            terminal.set_appearance(appearance)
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
        self.profiles = replace(self.profiles, default=self.profiles.find(default))
        self.show_toolbar(toolbar.load(self.profiles))
        self.clicks = clicks.load()
        self.shortcuts = shortcuts.load()
        for window in self.windows:
            window.show_shortcuts(self.shortcuts)
        self.show_appearance(load_appearance())

    def show_toolbar(self, buttons: list[str]) -> None:
        self.toolbar = buttons
        for window in self.windows:
            window.show_toolbar()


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
