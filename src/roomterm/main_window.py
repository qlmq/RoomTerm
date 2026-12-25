"""Main window: terminal panes arranged with the Qt Advanced Docking System."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import replace
from functools import partial
from itertools import count
from typing import TYPE_CHECKING

import PySide6QtAds as ads
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QKeySequence, QMouseEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QGraphicsOpacityEffect,
    QInputDialog,
    QMenu,
    QMessageBox,
    QWidget,
)

from roomterm import elevation, settings, theme, toolbar
from roomterm.appearance import COLOR_SCHEMES, Appearance, is_dark
from roomterm.claude_sessions import ClaudeSession, find_sessions
from roomterm.i18n import tr
from roomterm.lifetime import keep_until_destroyed
from roomterm.native_frame import CustomTitleBarWindow, set_caption_color
from roomterm.profiles import ShellProfile
from roomterm.scheme_list import SchemePopup
from roomterm.session_store import SavedPane, SavedWindow, describe, is_automatic
from roomterm.settings_dialog import SettingsDialog
from roomterm.shortcuts import commands
from roomterm.terminal_widget import TerminalWidget
from roomterm.title_bar import command_button, separator, shell_button, space

if TYPE_CHECKING:
    from roomterm.window_manager import WindowManager

MAX_CLOSED_PANES = 20

WM_QUERYENDSESSION, WM_ENDSESSION = 0x0011, 0x0016


class MainWindow(CustomTitleBarWindow):
    def __init__(self, manager: WindowManager) -> None:
        super().__init__()
        self.manager = manager
        self._closing = False
        self.is_handed_over = False  # To a window of the administrator.
        self._last_focused = ""
        self._closing_panes: list[ads.CDockWidget] = []  # Asked to close.
        self._closed_panes: list[SavedPane] = []  # The one closed last comes last.
        self.session: str | None = None  # The named session it belongs to.
        self.slot = 0
        self._session_name = ""
        self.name = ""  # Empty unless the user chose one.
        self.color_scheme = ""  # Empty for that from the settings.
        self.appearance = manager.appearance  # With what is shown here.
        self.colors = theme.colors()
        self._shown_style: tuple | None = None
        self._update_title()
        self.resize(1200, 700)

        self.dock_manager = ads.CDockManager(self)
        self.dock_manager.focusedDockWidgetChanged.connect(self._on_focus_changed)
        self.dock_manager.floatingWidgetCreated.connect(self._on_floating_created)
        self.dock_manager.installEventFilter(self)
        self.dock_manager.dockAreaCreated.connect(self._on_area_created)

        handlers = {
            "new_tab": lambda: self.add_pane(ads.CenterDockWidgetArea),
            "split_right": lambda: self.add_pane(ads.RightDockWidgetArea),
            "split_down": lambda: self.add_pane(ads.BottomDockWidgetArea),
            "close_pane": self.close_current_pane,
            "close_others": self.close_other_tabs,
            "close_group": partial(self._on_group, self._close_group),
            "close_other_groups": partial(self._on_group, self._close_other_groups),
            "reopen_pane": lambda: self.reopen_pane(),
            "rename_tab": lambda: self.rename_pane(self.focused_pane()),
            "move_tab": self._show_move_menu,
            "detach_tab": self.detach_current_tab,
            "detach_group": partial(self._on_group, ads.CDockAreaWidget.setFloating),
            "color_scheme": self._show_schemes,
            "new_window": lambda: manager.open_window(),
            "rename_window": self.rename,
            "sessions": lambda: manager.show_sessions(self),
            "reopen_elevated": lambda: manager.reopen_elevated(self),
            "settings": lambda: self.open_settings(),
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
        app_menu = QMenu(self)
        # The settings are also here because their button can be removed.
        for command in (
            "rename_window", "sessions", "reopen_elevated", "color_scheme", "settings",
        ):  # fmt: skip
            app_menu.addAction(self._commands[command])
        app_menu.addSeparator()
        for command in ("restart", "quit"):
            app_menu.addAction(self._commands[command])
        self._commands["reopen_elevated"].setVisible(not elevation.is_admin())
        if manager.is_elevated:
            self._commands["sessions"].setVisible(False)  # Nothing is saved.
            self.title_bar.show_shield()
        self.show_shortcuts(manager.shortcuts)
        self.title_bar.set_app_menu(app_menu)
        self.show_toolbar()
        self.show_appearance(manager.appearance)

    def _on_area_created(self, area: ads.CDockAreaWidget) -> None:
        bar = area.titleBar()
        bar.installEventFilter(self)
        theme.refresh_dock_icons(bar, self.colors)  # The library has those in use.

    def _on_floating_created(self, floating: ads.CFloatingDockContainer) -> None:
        set_caption_color(int(floating.winId()), self.colors.chrome)
        floating.addActions(self.actions())  # The shortcuts.
        if self.manager.is_elevated:
            # The library sets the title to that of the tab, now and later.
            floating.windowTitleChanged.connect(
                lambda title: floating.setWindowTitle(_elevated_title(title))
            )

    def show_appearance(self, appearance: Appearance) -> None:
        """Take over the appearance, except for the colors if the window has its own.
        `theme` has the others and the font already."""
        # Of the app, and by that of the native title bars.
        is_app_dark = is_dark(appearance.color_scheme)
        scheme = self.color_scheme or appearance.color_scheme
        self.appearance = appearance = replace(appearance, color_scheme=scheme)
        for terminal in self.terminals():
            terminal.set_appearance(appearance)
        style = (
            self.color_scheme, scheme, is_app_dark, appearance.tabs, appearance.ui_font_family,
        )  # fmt: skip
        if style == self._shown_style:
            return
        self._shown_style = style
        self.colors = theme.Colors.of(scheme)
        if self.color_scheme:
            self.setStyleSheet(theme.own_style(self.colors))
        elif self.styleSheet():
            self.setStyleSheet("")
        # When the app turns from light to dark or back, the docking library loads its
        # own style in an event posted to the window: let it, before setting ours.
        if handle := self.windowHandle():
            QCoreApplication.sendPostedEvents(handle)
        self.dock_manager.setStyleSheet(theme.dock_style(appearance.tabs, self.colors))
        self._color_captions()
        # Once more: Qt makes all of them light or dark as the app, in a later event.
        QTimer.singleShot(0, self, self._color_captions)
        theme.refresh_dock_icons(self.dock_manager, self.colors)
        for dock in self._docks():
            tab = dock.tabWidget()
            tab.setActiveTab(tab.isActiveTab())  # Has it look at the library's flags.
            self._show_close_button(tab, tab.underMouse())
        self.title_bar.refresh_icons(self.colors)
        for command, action in self._commands.items():
            action.setIcon(theme.icon(toolbar.icon_name(command), self.colors))

    def _color_captions(self) -> None:
        for floating in self.dock_manager.floatingWidgets():
            set_caption_color(int(floating.winId()), self.colors.chrome)

    def show_scheme(self, scheme: str) -> None:
        """Give this window its own color scheme, or with "" that from the settings."""
        self.color_scheme = scheme
        self.show_appearance(self.manager.appearance)

    def show_shortcuts(self, shortcuts: dict[str, QKeySequence]) -> None:
        for command, keys in shortcuts.items():
            action = self._commands[command]
            action.setShortcut(keys)
            text = action.text()
            action.setToolTip(text if keys.isEmpty() else f"{text} ({keys.toString()})")

    def show_toolbar(self) -> None:
        """Take over the buttons from the manager."""
        hints = [tr("Alt+click: split right"), tr("Shift+click: new window")]
        if not elevation.is_admin():
            hints.append(tr("Ctrl+click: as administrator"))
        shells = {profile.name: profile for profile in self.manager.profiles.profiles}
        items: list[QWidget] = []
        for button in self.manager.toolbar:
            if button == toolbar.SEPARATOR:
                items.append(separator())
            elif button == toolbar.SPACE:
                items.append(space())
            elif profile := shells.get(toolbar.shell_of(button)):
                items.append(shell_button(
                    theme.shell_icon(profile),
                    "\n".join([profile.name, *hints]),
                    partial(self._on_shell_clicked, profile),
                    partial(self._show_shell_menu, profile),
                ))  # fmt: skip
            elif (action := self._commands.get(button)) and action.isVisible():
                items.append(command_button(action, partial(self._show_button_menu, button)))
        self.title_bar.toolbar.set_items(items)

    def _on_shell_clicked(self, profile: ShellProfile) -> None:
        """The same modifier keys as in Windows Terminal."""
        held = QApplication.keyboardModifiers()
        if held & Qt.KeyboardModifier.ControlModifier and not elevation.is_admin():
            self.manager.open_elevated(self, profile)
        elif held & Qt.KeyboardModifier.ShiftModifier:
            self.manager.open_window(profile)
        elif held & Qt.KeyboardModifier.AltModifier:
            self.add_pane(ads.RightDockWidgetArea, profile)
        else:
            self.add_pane(ads.CenterDockWidgetArea, profile)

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
        menu.addAction(
            tr("Open in new window"), partial(self.manager.open_window, profile)
        )
        if not elevation.is_admin():
            menu.addAction(
                theme.icon("shield", self.colors), tr("Open as administrator"),
                partial(self.manager.open_elevated, self, profile),
            )  # fmt: skip
        menu.addSeparator()
        self._add_toolbar_actions(menu, toolbar.shell_button(profile.name))
        return menu

    def _show_button_menu(self, button: str, position: QPoint) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._add_toolbar_actions(menu, button)
        menu.popup(position)

    def _add_toolbar_actions(self, menu: QMenu, button: str) -> None:
        menu.addAction(tr("Hide from the toolbar"), partial(self._hide_button, button))
        menu.addAction(
            tr("Customize the toolbar..."), lambda: self.open_settings(on_toolbar=True)
        )

    def _hide_button(self, button: str) -> None:
        left = [other for other in self.manager.toolbar if other != button]
        try:
            settings.update(toolbar.to_settings(left, self.manager.profiles))
        except OSError as error:
            message = tr("The settings could not be saved:\n{error}").format(error=error)
            QMessageBox.warning(self, "RoomTerm", message)
            return
        self.manager.show_toolbar(left)

    def _show_schemes(self) -> None:
        default = self.manager.appearance.color_scheme
        popup = SchemePopup(self, self.color_scheme, default)
        popup.show_colors(self.colors)

        def show(scheme: str) -> None:
            self.show_scheme(scheme)
            popup.show_colors(self.colors)

        popup.tried.connect(show)
        popup.kept.connect(lambda: self.manager.autosave())
        popup.open_at(self.title_bar.place_below(self._commands["color_scheme"]))

    def open_settings(self, on_toolbar: bool = False) -> None:
        dialog = SettingsDialog(self, self.manager.profiles)
        if on_toolbar:
            dialog.show_toolbar_page()
        # Tried on the windows while choosing, like the colors, tabs and interface font.
        dialog.toolbar_chosen.connect(self.manager.show_toolbar)
        dialog.style_chosen.connect(self.manager.show_appearance)
        dialog.exec()
        dialog.deleteLater()
        self.manager.apply_settings()  # After Cancel, this goes back to the saved ones.

    def terminals(self) -> list[TerminalWidget]:
        return [dock.widget() for dock in self._docks()]

    def shells(self) -> dict[int, ads.CDockWidget]:
        """The panes whose shell is running, by its process ID."""
        docks = self._docks()
        return {pid: dock for dock in docks if (pid := dock.widget().session.pid)}

    def mark_claude(self, shells: dict[int, str], step: int) -> None:
        """Show by their icons in which panes Claude Code runs, and its status:
        see `shells_with_claude`. `step` is that of the turning icon."""
        for dock in self._docks():
            terminal = dock.widget()
            status = shells.get(terminal.session.pid)
            if status != terminal.claude_status:
                terminal.set_claude_status(status)
                self._show_icon(dock, step)

    def turn_working_icons(self, step: int) -> None:
        for dock in self._docks():
            if dock.widget().claude_status == "busy":
                self._show_icon(dock, step)

    def _show_icon(self, dock: ads.CDockWidget, step: int) -> None:
        terminal = dock.widget()
        match terminal.claude_status:
            case None:
                icon = theme.shell_icon(terminal.profile)
            case "busy":
                icon = theme.working_icon(step)
            case "waiting":
                icon = theme.icon("claude-waiting")
            case "shell":  # Done, but a command it started goes on in the background.
                icon = theme.icon("claude-shell")
            case _:
                icon = theme.icon("claude")
        dock.setIcon(icon)

    def focused_pane(self) -> ads.CDockWidget | None:
        """The pane used last in this window."""
        return self.dock_manager.findDockWidget(self._last_focused)

    # PySide makes what a method of the library returns a child of the object asked. Asking
    # a child for what it is in would make the two each other's children, which can crash
    # when the garbage collector finds them (seen on macOS). So these start from the dock
    # manager, and nothing calls CDockAreaWidget.dockWidgets(),
    # CDockAreaTitleBar.dockAreaWidget() and the like.

    def _docks(self) -> list[ads.CDockWidget]:
        return list(self.dock_manager.dockWidgetsMap().values())

    def _docks_in(self, area: ads.CDockAreaWidget) -> list[ads.CDockWidget]:
        """In the order of the tabs."""
        docks = [dock for dock in self._docks() if dock.dockAreaWidget() is area]
        return sorted(docks, key=area.index)

    def _shown_in(self, area: ads.CDockAreaWidget) -> ads.CDockWidget | None:
        return next((dock for dock in self._docks_in(area) if dock.isCurrentTab()), None)

    def _area_of(self, bar: ads.CDockAreaTitleBar) -> ads.CDockAreaWidget:
        areas = (dock.dockAreaWidget() for dock in self._docks())
        return next(area for area in areas if area and area.titleBar() is bar)

    def _docks_beside(self, area: ads.CDockAreaWidget) -> list[ads.CDockWidget]:
        """Those in the other groups of the same window: a detached one is a window of its
        own."""
        docks = self._docks()
        window = next(d.floatingDockContainer() for d in docks if d.dockAreaWidget() is area)
        return [
            dock
            for dock in docks
            if dock.dockAreaWidget() is not area and dock.floatingDockContainer() is window
        ]

    def _dock_of(self, tab: ads.CDockWidgetTab) -> ads.CDockWidget:
        return next(dock for dock in self._docks() if dock.tabWidget() is tab)

    def add_pane(
        self,
        area: ads.DockWidgetArea,
        profile: ShellProfile | None = None,
        beside: ads.CDockAreaWidget | None = None,
    ) -> ads.CDockWidget:
        """Open a pane next to the current one, or as a tab for the center area. The
        current one is the focused pane, or the one shown in `beside`.

        Without a `profile`, it runs the same shell as the current pane, or for a tab the
        default one if the settings say so.
        """
        current = self._shown_in(beside) if beside else self.focused_pane()
        if profile is None:
            is_tab = area == ads.CenterDockWidgetArea
            if current and not (is_tab and settings.get(settings.NEW_TAB_USES_DEFAULT, False)):
                profile = current.widget().profile
            else:
                profile = self.manager.profiles.default
        terminal = self._start_terminal(profile)
        return self._insert_pane(area, current, self._unused_title(profile), terminal)

    def _insert_pane(
        self,
        area: ads.DockWidgetArea,
        current: ads.CDockWidget | None,
        title: str,
        terminal: TerminalWidget,
    ) -> ads.CDockWidget:
        used = self.dock_manager.dockWidgetsMap()
        number = next(n for n in count(1) if f"pane-{n}" not in used)
        dock = self._create_dock(f"pane-{number}", title, terminal)
        self.dock_manager.addDockWidget(
            area, dock, current.dockAreaWidget() if current else None
        )
        dock.widget().focus_terminal()
        self._last_focused = dock.objectName()  # The library may tell only later.
        return dock

    def reopen_pane(self, beside: ads.CDockAreaWidget | None = None) -> None:
        """Open the pane closed last again, with a new shell, as a tab next to the
        current one (as in `add_pane`)."""
        if not self._closed_panes:
            return
        pane = self._closed_panes.pop()
        profile = self.manager.profiles.find(pane.profile)
        is_running = pane.command in self.manager.running_conversations()
        terminal = self._start_terminal(profile, pane.cwd, None if is_running else pane.command)
        current = self._shown_in(beside) if beside else self.focused_pane()
        title = self._title_from_elsewhere(pane.title, profile)
        self._insert_pane(ads.CenterDockWidgetArea, current, title, terminal)

    def move_pane(self, dock: ads.CDockWidget, target: MainWindow | None = None) -> None:
        """Move the pane to the other window, or to a new one, as a tab next to the
        current one there. Its shell goes on running. A window left empty closes."""
        target = target or self.manager.create_window()
        title, area = dock.windowTitle(), dock.dockAreaWidget()
        keep_until_destroyed(dock)
        terminal = dock.takeWidget()
        terminal.finished.disconnect()  # It would close the pane here.
        self.dock_manager.removeDockWidget(dock)
        dock.deleteLater()
        terminal.set_appearance(target.appearance)
        title = target._title_from_elsewhere(title, terminal.profile)
        target._insert_pane(ads.CenterDockWidgetArea, target.focused_pane(), title, terminal)
        target.show()

        left = self._docks()
        if left:
            # Where to go on when the user comes back.
            shown = [pane for pane in left if pane.isCurrentTab()]
            nearest = next((pane for pane in shown if pane.dockAreaWidget() is area), shown[0])
            self._last_focused = nearest.objectName()
            nearest.widget().focus_terminal()
        else:
            self.close()
        self.manager.bring_to_front(target)
        terminal.focus_terminal()

    def _on_close_requested(self, dock: ads.CDockWidget) -> None:
        """Called when the user closes the pane. Those closed together, like the other
        tabs or a detached window, are confirmed together."""
        self._closing_panes.append(dock)
        if len(self._closing_panes) == 1:
            QTimer.singleShot(0, self, self._close_requested_panes)

    def _close_requested_panes(self) -> None:
        docks, self._closing_panes = self._closing_panes, []
        if self._closing or not self.manager.may_close(self, docks):
            return
        for dock in docks:
            # Its shell may have ended meanwhile, which closes it too.
            if dock in self._docks():
                dock.closeDockWidget()

    def _on_pane_closed(self, dock: ads.CDockWidget) -> None:
        """Called when the pane is gone from the layout, with its shell still there."""
        terminal = dock.widget()
        keep_until_destroyed(dock, terminal)
        pid = terminal.session.pid
        self._closed_panes.append(self._saved_pane(dock, find_sessions({pid}) if pid else {}))
        del self._closed_panes[:-MAX_CLOSED_PANES]
        terminal.shutdown()

    def _unused_title(self, profile: ShellProfile, own: ads.CDockWidget | None = None) -> str:
        """The automatic title for a pane; `own` is the pane if it exists already."""
        titles = {dock.windowTitle() for dock in self._docks() if dock is not own}
        names = (profile.name if n == 1 else f"{profile.name} ({n})" for n in count(1))
        return next(name for name in names if name not in titles)

    def _title_from_elsewhere(self, title: str, profile: ShellProfile) -> str:
        """The title for a pane that had this one before: automatic ones are numbered
        anew."""
        return self._unused_title(profile) if is_automatic(title, profile.name) else title

    def rename_pane(self, dock: ads.CDockWidget | None) -> None:
        if dock is None:
            return
        title, accepted = QInputDialog.getText(
            self, "RoomTerm", tr("Name of the tab (empty for the automatic one):"),
            text=dock.windowTitle(),
        )  # fmt: skip
        # The shell may have ended in the meantime, and closed the pane.
        if accepted and dock in self._docks():
            title = title.strip() or self._unused_title(dock.widget().profile, dock)
            dock.setWindowTitle(title)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Sees the events of the tabs, of the bars they are on, and of the docking area."""
        click = _click(watched, event)
        if not isinstance(watched, ads.CDockWidgetTab):
            if click and self._on_bar_clicked(watched, event, click):
                return True
            is_bar = isinstance(watched, ads.CDockAreaTitleBar)
            if is_bar and event.type() == QEvent.Type.ContextMenu:
                self._create_bar_menu(self._area_of(watched)).popup(event.globalPos())
                return True
        elif click:
            self._on_tab_clicked(self._dock_of(watched), click)
            return True  # The library would detach the tab after a double click.
        elif event.type() == QEvent.Type.ContextMenu:
            self._create_tab_menu(watched).popup(event.globalPos())
            return True
        elif event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self._show_close_button(watched, event.type() == QEvent.Type.Enter)
        return super().eventFilter(watched, event)

    def _on_tab_clicked(self, dock: ads.CDockWidget, click: str) -> None:
        match self.manager.clicks[f"tab_{click}"]:
            case "rename":
                self.rename_pane(dock)
            case "close":
                dock.requestCloseDockWidget()
            case "detach":
                dock.setFloating()

    def _on_bar_clicked(self, watched: QWidget, event: QMouseEvent, click: str) -> bool:
        """Handle a click beside the tabs, or anywhere in a window without panes. False
        if it was somewhere else."""
        if isinstance(watched.childAt(event.position().toPoint()), QAbstractButton):
            return False
        area = None
        if isinstance(watched, ads.CDockAreaTitleBar):
            area = self._area_of(watched)
        elif self._docks():
            return False
        match self.manager.clicks[f"bar_{click}"]:
            case "new_tab":
                self.add_pane(ads.CenterDockWidgetArea, beside=area)
            case "reopen":
                self.reopen_pane(beside=area)
            case "detach_all" if area:
                area.setFloating()
        return True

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
        menu.setStyleSheet(self.styleSheet())  # It is not a child of the window.
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        first = menu.actions()[0]
        dock = self._dock_of(tab)
        rename = QAction(tr("Rename tab..."), menu)
        rename.triggered.connect(lambda: self.rename_pane(dock))
        menu.insertAction(first, rename)
        menu.insertMenu(first, self._create_move_menu(dock, menu))
        menu.insertSeparator(first)
        return menu

    def _create_bar_menu(self, group: ads.CDockAreaWidget) -> QMenu:
        """Instead of the library's, which does not close other groups if their panes are
        asked about first."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("Detach group"), group.setFloating)
        menu.addAction(tr("Close group"), partial(self._close_group, group))
        if self._docks_beside(group):
            menu.addAction(tr("Close other groups"), partial(self._close_other_groups, group))
        return menu

    def _create_move_menu(self, dock: ads.CDockWidget, parent: QWidget) -> QMenu:
        """The windows to move the pane to, the one used last first."""
        menu = QMenu(tr("Move to another window"), parent)
        others = [window for window in reversed(self.manager.windows) if window is not self]
        for window in others:
            name = window.shown_name or describe([window.state({})])
            action = menu.addAction(name.replace("&", "&&"))
            action.triggered.connect(lambda *_, to=window: self.move_pane(dock, to))
        menu.addSeparator()
        new = menu.addAction(tr("New window"))
        new.triggered.connect(lambda: self.move_pane(dock))
        new.setEnabled(len(self.terminals()) > 1)  # Else it would only replace this one.
        menu.setEnabled(bool(others) or new.isEnabled())
        return menu

    def _start_terminal(
        self, profile: ShellProfile, cwd: str | None = None, command: str | None = None
    ) -> TerminalWidget:
        terminal = self.manager.take_terminal(self.appearance)
        terminal.run(profile, cwd, command)
        return terminal

    def _create_dock(
        self, pane_id: str, title: str, terminal: TerminalWidget
    ) -> ads.CDockWidget:
        dock = ads.CDockWidget(self.dock_manager, title)
        dock.setObjectName(pane_id)
        dock.setWidget(terminal, ads.CDockWidget.ForceNoScrollArea)
        self._show_icon(dock, self.manager.working_step)
        dock.setFeature(ads.CDockWidget.DockWidgetDeleteOnClose, True)
        dock.setFeature(ads.CDockWidget.CustomCloseHandling, True)
        dock.closeRequested.connect(partial(self._on_close_requested, dock))
        dock.tabWidget().installEventFilter(self)
        theme.refresh_dock_icons(dock.tabWidget(), self.colors)
        self._show_close_button(dock.tabWidget(), False)
        dock.closed.connect(partial(self._on_pane_closed, dock))
        terminal.finished.connect(lambda code: code == 0 and dock.closeDockWidget())
        return dock

    def set_session(self, session: str | None, slot: int = 0, name: str = "") -> None:
        """Make this one of the windows of a named session, or of none."""
        self.session, self.slot = session, slot
        # Numbered like the tabs, to tell the windows apart.
        self._session_name = f"{name} ({slot + 1})" if slot else name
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
        if saved.color_scheme in COLOR_SCHEMES:
            self.show_scheme(saved.color_scheme)
        self.restoreGeometry(saved.geometry)
        for pane in saved.panes:
            profile = self.manager.profiles.find(pane.profile)
            terminal = self._start_terminal(profile, pane.cwd, pane.command)
            dock = self._create_dock(pane.id, pane.title, terminal)
            self.dock_manager.addDockWidget(ads.RightDockWidgetArea, dock)
        # On failure the panes simply stay side by side as added above.
        if not self.dock_manager.restoreState(saved.dock_state):
            print("saved layout could not be applied", file=sys.stderr)
        for dock in self._docks():
            if dock.isClosed():  # Listed as a pane but absent from the layout.
                dock.toggleView(True)
        if focused := self.dock_manager.findDockWidget(saved.focused or ""):
            self._last_focused = focused.objectName()
            # Once the windows are shown, since the pane may be in a floating one.
            QTimer.singleShot(0, focused, lambda: self._activate_pane(focused))

    @staticmethod
    def _activate_pane(dock: ads.CDockWidget) -> None:
        dock.window().activateWindow()
        dock.widget().focus_terminal()

    def state(self, claude: dict[int, ClaudeSession]) -> SavedWindow:
        """What to save; `claude` has the sessions running in the shells, by process ID."""
        focused = self.focused_pane()
        return SavedWindow(
            geometry=self.saveGeometry().data(),
            dock_state=self.dock_manager.saveState().data(),
            panes=[self._saved_pane(dock, claude) for dock in self._docks()],
            focused=focused.objectName() if focused else None,
            session=self.session,
            slot=self.slot,
            name=self.name,
            color_scheme=self.color_scheme,
        )

    @staticmethod
    def _saved_pane(dock: ads.CDockWidget, claude: dict[int, ClaudeSession]) -> SavedPane:
        terminal = dock.widget()
        if session := claude.get(terminal.session.pid):
            cwd, command = session.cwd, session.command
        else:
            cwd, command = terminal.cwd, terminal.pending_command()
        name = terminal.profile.name
        return SavedPane(dock.objectName(), dock.windowTitle(), name, cwd, command)

    def close_current_pane(self) -> None:
        if current := self.focused_pane():
            current.requestCloseDockWidget()

    def close_other_tabs(self) -> None:
        if current := self.focused_pane():
            for dock in self._docks_in(current.dockAreaWidget()):
                if dock is not current:
                    dock.requestCloseDockWidget()

    def _on_group(self, act: Callable[[ads.CDockAreaWidget], None], *_) -> None:
        """Do it with the tabs that the current pane is one of."""
        if current := self.focused_pane():
            act(current.dockAreaWidget())

    def _close_group(self, group: ads.CDockAreaWidget) -> None:
        for dock in self._docks_in(group):
            dock.requestCloseDockWidget()

    def _close_other_groups(self, group: ads.CDockAreaWidget) -> None:
        for dock in self._docks_beside(group):
            dock.requestCloseDockWidget()

    def detach_current_tab(self) -> None:
        current = self.focused_pane()
        if current and not current.isFloating():
            current.setFloating()

    def _show_move_menu(self) -> None:
        if current := self.focused_pane():
            menu = self._create_move_menu(current, self)
            menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            # At the button, or with the keyboard shortcut in the pane.
            is_clicked = self.title_bar.underMouse()
            menu.popup(QCursor.pos() if is_clicked else current.mapToGlobal(QPoint(8, 8)))

    def _on_focus_changed(self, _old, new) -> None:
        # The library tells every window of the focused pane, wherever that is.
        if new and new in self._docks():
            self._last_focused = new.objectName()
            if isinstance(terminal := new.widget(), TerminalWidget):
                terminal.focus_terminal()

    def nativeEvent(self, event_type, message):
        native = wintypes.MSG.from_address(int(message))
        kind = native.message
        if kind == elevation.TAKE_OVER_MESSAGE:
            QTimer.singleShot(0, self, lambda: self.manager.hand_over(self))
            return True, 0
        if kind == WM_QUERYENDSESSION:
            self.manager.is_windows_ending = True
        elif kind == WM_ENDSESSION:  # Without wParam, it goes on after all.
            self.manager.is_windows_ending = bool(native.wParam)
        return super().nativeEvent(event_type, message)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.manager.window_activated(self)
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        if self._closing:
            return
        requested = time.monotonic()
        if not self.manager.may_close(self):
            event.ignore()
            return
        self._closing = True
        self.manager.window_closing(self, requested)
        for terminal in self.terminals():
            terminal.shutdown()
        keep_until_destroyed(self.dock_manager, *self._docks(), *self.terminals())
        keep_until_destroyed(self)
        # Also closes floating windows, which would keep the app running.
        self.dock_manager.deleteLater()
        super().closeEvent(event)


def _click(widget: QWidget, event: QEvent) -> str:
    """Which click with an action of its own this is, if any: "double" or "middle"."""
    is_double = event.type() == QEvent.Type.MouseButtonDblClick
    if not is_double and event.type() != QEvent.Type.MouseButtonRelease:
        return ""
    if not widget.rect().contains(event.position().toPoint()):
        return ""  # Released somewhere else.
    if is_double:
        return "double" if event.button() == Qt.MouseButton.LeftButton else ""
    return "middle" if event.button() == Qt.MouseButton.MiddleButton else ""


def _elevated_title(title: str) -> str:
    mark = tr("Administrator: {title}")
    is_marked = title.startswith(mark.format(title=""))
    return title if is_marked else mark.format(title=title)
