"""Main window: terminal panes arranged with the Qt Advanced Docking System."""

from __future__ import annotations

import sys
from ctypes import wintypes
from dataclasses import replace
from functools import partial
from itertools import count
from typing import TYPE_CHECKING

import PySide6QtAds as ads
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QGraphicsOpacityEffect,
    QInputDialog,
    QMenu,
    QMessageBox,
)

from roomterm import elevation, settings, theme
from roomterm.appearance import Appearance
from roomterm.claude_sessions import ClaudeSession
from roomterm.i18n import tr
from roomterm.native_frame import CustomTitleBarWindow, set_caption_color
from roomterm.profiles import ShellProfile
from roomterm.session_store import SavedPane, SavedWindow
from roomterm.settings_dialog import SettingsDialog
from roomterm.shortcuts import commands
from roomterm.terminal_widget import TerminalWidget

if TYPE_CHECKING:
    from roomterm.window_manager import WindowManager


class MainWindow(CustomTitleBarWindow):
    def __init__(self, manager: WindowManager) -> None:
        super().__init__()
        self.manager = manager
        self._closing = False
        self.is_handed_over = False  # To a window of the administrator.
        self._last_focused = ""
        self.session: str | None = None  # The named session it belongs to.
        self.slot = 0
        self._session_name = ""
        self.name = ""  # Empty unless the user chose one.
        self._shown_style: tuple | None = None
        self._update_title()
        self.resize(1200, 700)

        self.dock_manager = ads.CDockManager(self)
        self.dock_manager.focusedDockWidgetChanged.connect(self._on_focus_changed)
        self.dock_manager.floatingWidgetCreated.connect(self._on_floating_created)

        handlers = {
            "new_tab": lambda: self.add_pane(ads.CenterDockWidgetArea),
            "split_right": lambda: self.add_pane(ads.RightDockWidgetArea),
            "split_down": lambda: self.add_pane(ads.BottomDockWidgetArea),
            "close_pane": self.close_current_pane,
            "rename_tab": lambda: self.rename_pane(self.focused_pane()),
            "new_window": lambda: manager.open_window(),
            "rename_window": self.rename,
            "sessions": lambda: manager.show_sessions(self),
            "reopen_elevated": lambda: manager.reopen_elevated(self),
            "settings": self.open_settings,
            "restart": lambda: manager.quit(restart=True),
            "quit": lambda: manager.quit(),
        }
        self._commands: dict[str, QAction] = {}
        for command in commands():
            action = QAction(command.text, self)
            # Not for the whole application: each window has its own.
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(handlers[command.id])
            self.addAction(action)
            self._commands[command.id] = action
        self._icon_actions = {
            "split-right": self._commands["split_right"],
            "split-down": self._commands["split_down"],
            "shield": self._commands["reopen_elevated"],
            "settings": self._commands["settings"],
        }
        self.title_bar.add_tool(self._commands["split_right"])
        self.title_bar.add_tool(self._commands["split_down"])
        self.title_bar.set_settings_action(self._commands["settings"])
        app_menu = QMenu(self)
        app_menu.addAction(self._commands["rename_window"])
        app_menu.addAction(self._commands["sessions"])
        app_menu.addAction(self._commands["reopen_elevated"])
        app_menu.addSeparator()
        app_menu.addAction(self._commands["restart"])
        app_menu.addAction(self._commands["quit"])
        self._commands["reopen_elevated"].setVisible(not elevation.is_admin())
        if manager.is_elevated:
            self._commands["sessions"].setVisible(False)  # Nothing is saved.
            self.title_bar.show_shield()
        self.show_shortcuts(manager.shortcuts)
        self.title_bar.set_app_menu(app_menu)
        self.update_shell_buttons()
        self.show_appearance(manager.appearance)

    def _on_floating_created(self, floating: ads.CFloatingDockContainer) -> None:
        set_caption_color(int(floating.winId()), theme.colors().chrome)
        floating.addActions(self.actions())  # The shortcuts.
        if self.manager.is_elevated:
            # The library sets the title to that of the tab, now and later.
            floating.windowTitleChanged.connect(
                lambda title: floating.setWindowTitle(_elevated_title(title))
            )

    def show_appearance(self, appearance: Appearance) -> None:
        """Take over the appearance, whose colors have been applied to the application."""
        for terminal in self.terminals():
            terminal.set_appearance(appearance)
        style = appearance.color_scheme, appearance.tabs
        if style == self._shown_style:
            return
        self._shown_style = style
        # When the window turns from light to dark or back, the docking library loads
        # its own style in an event posted to the window: let it, before setting ours.
        if handle := self.windowHandle():
            QCoreApplication.sendPostedEvents(handle)
        self.dock_manager.setStyleSheet(theme.dock_style(appearance.tabs))
        for floating in self.dock_manager.floatingWidgets():
            set_caption_color(int(floating.winId()), theme.colors().chrome)
        theme.refresh_dock_icons(self.dock_manager)
        for dock in self.dock_manager.dockWidgetsMap().values():
            tab = dock.tabWidget()
            tab.setActiveTab(tab.isActiveTab())  # Has it look at the library's flags.
            self._show_close_button(tab, tab.underMouse())
        self.title_bar.refresh_icons()
        for name, action in self._icon_actions.items():
            action.setIcon(theme.icon(name))

    def show_shortcuts(self, shortcuts: dict[str, QKeySequence]) -> None:
        for command, keys in shortcuts.items():
            action = self._commands[command]
            action.setShortcut(keys)
            text = action.text()
            action.setToolTip(text if keys.isEmpty() else f"{text} ({keys.toString()})")

    def update_shell_buttons(self) -> None:
        self.title_bar.clear_shells()
        hidden = settings.get(settings.HIDDEN_SHELLS, [])
        for profile in self.manager.profiles.profiles:
            if profile.name in hidden:
                continue
            self.title_bar.add_shell(
                theme.shell_icon(profile),
                tr("{shell} (Alt+click: split right)").format(shell=profile.name),
                partial(self._on_shell_clicked, profile),
                partial(self._show_shell_menu, profile),
            )

    def _on_shell_clicked(self, profile: ShellProfile) -> None:
        alt = QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier
        self.add_pane(
            ads.RightDockWidgetArea if alt else ads.CenterDockWidgetArea, profile
        )

    def _show_shell_menu(self, profile: ShellProfile, position: QPoint) -> None:
        self._create_shell_menu(profile).popup(position)

    def _create_shell_menu(self, profile: ShellProfile) -> QMenu:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for text, area in (
            (tr("New tab"), ads.CenterDockWidgetArea),
            (tr("Split right"), ads.RightDockWidgetArea),
            (tr("Split down"), ads.BottomDockWidgetArea),
        ):
            menu.addAction(text, partial(self.add_pane, area, profile))
        if not elevation.is_admin():
            menu.addAction(
                theme.icon("shield"), tr("Open as administrator"),
                partial(self.manager.open_elevated, self, profile),
            )  # fmt: skip
        menu.addSeparator()
        menu.addAction(tr("Hide from the toolbar"), partial(self._hide_shell, profile))
        return menu

    def _hide_shell(self, profile: ShellProfile) -> None:
        hidden = settings.get(settings.HIDDEN_SHELLS, [])
        try:
            settings.update({settings.HIDDEN_SHELLS: [*hidden, profile.name]})
        except OSError as error:
            message = tr("The settings could not be saved:\n{error}").format(error=error)
            QMessageBox.warning(self, "RoomTerm", message)
        self.manager.update_shell_buttons()

    def open_settings(self) -> None:
        dialog = SettingsDialog(self, self.manager.profiles)
        # Try colors and tabs on the windows while choosing.
        saved = self.manager.appearance
        dialog.style_chosen.connect(
            lambda chosen: self.manager.show_appearance(
                replace(saved, color_scheme=chosen.color_scheme, tabs=chosen.tabs)
            )
        )
        dialog.exec()
        dialog.deleteLater()
        self.manager.apply_settings()  # After Cancel, this goes back to the saved ones.

    def terminals(self) -> list[TerminalWidget]:
        return [dock.widget() for dock in self.dock_manager.dockWidgetsMap().values()]

    def shells(self) -> dict[int, ads.CDockWidget]:
        """The panes whose shell is running, by its process ID."""
        docks = self.dock_manager.dockWidgetsMap().values()
        return {pid: dock for dock in docks if (pid := dock.widget().session.pid)}

    def focused_pane(self) -> ads.CDockWidget | None:
        """The pane used last in this window."""
        # The library tells every window of the focused pane, wherever that is.
        current = self.dock_manager.focusedDockWidget()
        if current and current.dockManager() is self.dock_manager:
            return current
        return self.dock_manager.findDockWidget(self._last_focused)

    def add_pane(
        self, area: ads.DockWidgetArea, profile: ShellProfile | None = None
    ) -> ads.CDockWidget:
        """Open a pane next to the focused one, or as a tab for the center area.

        Without a `profile`, it runs the same shell as the focused pane.
        """
        current = self.focused_pane()
        if profile is None:
            profile = current.widget().profile if current else self.manager.profiles.default
        used = self.dock_manager.dockWidgetsMap()
        number = next(n for n in count(1) if f"pane-{n}" not in used)
        dock = self._create_pane(f"pane-{number}", self._unused_title(profile), profile)
        self.dock_manager.addDockWidget(
            area, dock, current.dockAreaWidget() if current else None
        )
        dock.widget().focus_terminal()
        return dock

    def _unused_title(self, profile: ShellProfile, own: ads.CDockWidget | None = None) -> str:
        """The automatic title for a pane; `own` is the pane if it exists already."""
        docks = self.dock_manager.dockWidgetsMap().values()
        titles = {dock.windowTitle() for dock in docks if dock is not own}
        names = (profile.name if n == 1 else f"{profile.name} ({n})" for n in count(1))
        return next(name for name in names if name not in titles)

    def rename_pane(self, dock: ads.CDockWidget | None) -> None:
        if dock is None:
            return
        title, accepted = QInputDialog.getText(
            self, "RoomTerm", tr("Name of the tab (empty for the automatic one):"),
            text=dock.windowTitle(),
        )  # fmt: skip
        # The shell may have ended in the meantime, and closed the pane.
        if accepted and dock in self.dock_manager.dockWidgetsMap().values():
            title = title.strip() or self._unused_title(dock.widget().profile, dock)
            dock.setWindowTitle(title)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Sees the events of the tabs."""
        if event.type() == QEvent.Type.MouseButtonDblClick:
            if event.button() == Qt.MouseButton.LeftButton:
                self.rename_pane(watched.dockWidget())
            return True  # The library would detach the tab.
        if event.type() == QEvent.Type.ContextMenu:
            self._create_tab_menu(watched).popup(event.globalPos())
            return True
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self._show_close_button(watched, event.type() == QEvent.Type.Enter)
        return super().eventFilter(watched, event)

    def _show_close_button(self, tab: ads.CDockWidgetTab, is_hovered: bool) -> None:
        """Show or hide it for the mode "hover"; the library does the others."""
        button = tab.findChild(QAbstractButton, "tabCloseButton")
        effect = None
        if self.manager.appearance.tabs.close_button == "hover" and not is_hovered:
            # Not hidden: the tab would change its width.
            effect = QGraphicsOpacityEffect(button, opacity=0)
        button.setGraphicsEffect(effect)

    def _create_tab_menu(self, tab: ads.CDockWidgetTab) -> QMenu:
        """The library's menu with our actions added."""
        menu = tab.buildContextMenu(None)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        first = menu.actions()[0]
        rename = QAction(tr("Rename tab..."), menu)
        rename.triggered.connect(lambda: self.rename_pane(tab.dockWidget()))
        menu.insertAction(first, rename)
        menu.insertSeparator(first)
        return menu

    def _create_pane(
        self,
        pane_id: str,
        title: str,
        profile: ShellProfile,
        cwd: str | None = None,
        command: str | None = None,
    ) -> ads.CDockWidget:
        terminal = self.manager.take_terminal()
        terminal.run(profile, cwd, command)
        dock = ads.CDockWidget(self.dock_manager, title)
        dock.setObjectName(pane_id)
        dock.setIcon(theme.shell_icon(profile))
        dock.setWidget(terminal, ads.CDockWidget.ForceNoScrollArea)
        dock.setFeature(ads.CDockWidget.DockWidgetDeleteOnClose, True)
        dock.tabWidget().installEventFilter(self)
        self._show_close_button(dock.tabWidget(), False)
        dock.closed.connect(terminal.shutdown)
        terminal.finished.connect(lambda code: code == 0 and dock.closeDockWidget())
        return dock

    def set_session(self, session: str | None, slot: int = 0, name: str = "") -> None:
        """Make this one of the windows of a named session, or of none."""
        self.session, self.slot, self._session_name = session, slot, name
        self._update_title()

    def rename(self) -> None:
        name, accepted = QInputDialog.getText(
            self, "RoomTerm", tr("Name of the window (may be empty):"), text=self.name
        )
        if accepted:
            self.name = name.strip()
            self._update_title()

    def _update_title(self) -> None:
        """The title is what the taskbar shows."""
        name = self.shown_name
        title = f"{name} - RoomTerm" if name else "RoomTerm"
        self.setWindowTitle(_elevated_title(title) if self.manager.is_elevated else title)

    @property
    def shown_name(self) -> str:
        return self.name or self._session_name

    def restore(self, saved: SavedWindow) -> None:
        """Reopen the saved panes, each with a new shell."""
        self.name = saved.name
        self._update_title()
        self.restoreGeometry(saved.geometry)
        for pane in saved.panes:
            profile = self.manager.profiles.find(pane.profile)
            dock = self._create_pane(pane.id, pane.title, profile, pane.cwd, pane.command)
            self.dock_manager.addDockWidget(ads.RightDockWidgetArea, dock)
        # On failure the panes simply stay side by side as added above.
        if not self.dock_manager.restoreState(saved.dock_state):
            print("saved layout could not be applied", file=sys.stderr)
        for dock in self.dock_manager.dockWidgetsMap().values():
            if dock.isClosed():  # Listed as a pane but absent from the layout.
                dock.toggleView(True)
        if focused := self.dock_manager.findDockWidget(saved.focused or ""):
            # Once the windows are shown, since the pane may be in a floating one.
            QTimer.singleShot(0, focused, lambda: self._activate_pane(focused))

    @staticmethod
    def _activate_pane(dock: ads.CDockWidget) -> None:
        dock.window().activateWindow()
        dock.widget().focus_terminal()

    def state(self, claude: dict[int, ClaudeSession]) -> SavedWindow:
        """What to save; `claude` has the sessions running in the shells, by process ID."""
        focused = self.focused_pane()
        panes = []
        for pane_id, dock in self.dock_manager.dockWidgetsMap().items():
            terminal = dock.widget()
            if session := claude.get(terminal.session.pid):
                cwd, command = session.cwd, session.command
            else:
                cwd, command = terminal.cwd, terminal.pending_command()
            name = terminal.profile.name
            panes.append(SavedPane(pane_id, dock.windowTitle(), name, cwd, command))
        return SavedWindow(
            geometry=self.saveGeometry().data(),
            dock_state=self.dock_manager.saveState().data(),
            panes=panes,
            focused=focused.objectName() if focused else None,
            session=self.session,
            slot=self.slot,
            name=self.name,
        )

    def close_current_pane(self) -> None:
        if current := self.focused_pane():
            current.closeDockWidget()

    def _on_focus_changed(self, _old, new) -> None:
        if new and new.dockManager() is self.dock_manager:
            self._last_focused = new.objectName()
            if isinstance(terminal := new.widget(), TerminalWidget):
                terminal.focus_terminal()

    def nativeEvent(self, event_type, message):
        kind = wintypes.MSG.from_address(int(message)).message
        if kind == elevation.TAKE_OVER_MESSAGE:
            QTimer.singleShot(0, self, lambda: self.manager.hand_over(self))
            return True, 0
        return super().nativeEvent(event_type, message)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.manager.window_activated(self)
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        if self._closing:
            return
        self._closing = True
        self.manager.window_closing(self)
        for terminal in self.terminals():
            terminal.shutdown()
        # Also closes floating windows, which would keep the app running.
        self.dock_manager.deleteLater()
        super().closeEvent(event)


def _elevated_title(title: str) -> str:
    mark = tr("Administrator: {title}")
    is_marked = title.startswith(mark.format(title=""))
    return title if is_marked else mark.format(title=title)
