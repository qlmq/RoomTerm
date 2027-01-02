"""Main window: terminal panes arranged with the Qt Advanced Docking System."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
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
    QBoxLayout,
    QGraphicsOpacityEffect,
    QMenu,
    QSplitter,
    QWidget,
)
from shiboken6 import getCppPointer

from roomterm import elevation, error_log, settings, theme, toolbar, virtual_desktops
from roomterm.appearance import (
    COLOR_SCHEMES,
    MAX_FONT_SIZE,
    MIN_FONT_SIZE,
    TAB_POSITIONS,
    Appearance,
    is_dark,
    tab_positions,
)
from roomterm.claude_sessions import ClaudeSession, find_sessions
from roomterm.i18n import tr
from roomterm.lifetime import keep_until_destroyed
from roomterm.messages import ask_text
from roomterm.native_frame import CustomTitleBarWindow, is_active_but_hidden, set_caption_color
from roomterm.profiles import ShellProfile
from roomterm.scheme_list import SchemePopup
from roomterm.session_store import SavedPane, SavedWindow, describe, is_automatic
from roomterm.settings_dialog import SettingsDialog, save_settings
from roomterm.shortcuts import alternatives, commands
from roomterm.tab_list import DEFAULT_HEIGHT, DEFAULT_WIDTH, MIN_WIDTH, Entry, TabList
from roomterm.terminal_view import Outline
from roomterm.terminal_widget import TerminalWidget
from roomterm.title_bar import command_button, separator, shell_button, space

if TYPE_CHECKING:
    from roomterm.window_manager import WindowManager

MAX_CLOSED_PANES = 20
_OPPOSITE = {
    ads.LeftDockWidgetArea: ads.RightDockWidgetArea,
    ads.RightDockWidgetArea: ads.LeftDockWidgetArea,
    ads.TopDockWidgetArea: ads.BottomDockWidgetArea,
    ads.BottomDockWidgetArea: ads.TopDockWidgetArea,
}
QWIDGETSIZE_MAX = (1 << 24) - 1  # Qt's own name for no limit.
_POSITION = "tabPosition"  # Property of a docking area; see `_place_tabs`.
# After panes moved. Windows may take a moment to activate another window.
_KEYBOARD_DELAY_MS = 100
_uses = count(1)  # To number the panes in the order of their use.

WM_QUERYENDSESSION, WM_ENDSESSION = 0x0011, 0x0016


class MainWindow(CustomTitleBarWindow):
    def __init__(self, manager: WindowManager) -> None:
        super().__init__()
        self.manager = manager
        self._closing = False
        self._is_restoring = False
        self.is_handed_over = False  # To a window of the administrator.
        self._desktop = ""
        self._closing_panes: list[ads.CDockWidget] = []  # Asked to close.
        self._closes_detached = False  # They are asked to because their window is.
        self._closed_panes: list[SavedPane] = []  # The one closed last comes last.
        self.session: str | None = None  # The named session it belongs to.
        self.slot = 0
        self._session_name = ""
        self.name = ""  # Empty unless the user chose one.
        self.color_scheme = ""  # Empty for that from the settings.
        self.has_list: bool | None = None  # The tab list. None for the settings.
        # Of the list, as last seen: beside the panes, and above or below them.
        self._list_width = max(settings.get(settings.TAB_LIST_WIDTH, DEFAULT_WIDTH), MIN_WIDTH)
        self._list_height = DEFAULT_HEIGHT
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
        # Several things change at once, and the library is not done with them yet.
        self._list_timer = QTimer(self, singleShot=True, interval=0)
        self._list_timer.timeout.connect(self._refresh_tab_list)
        self._keyboard_timer = QTimer(self, singleShot=True, interval=_KEYBOARD_DELAY_MS)
        self._keyboard_timer.timeout.connect(self._return_keyboard)
        self._outline_timer = QTimer(self, singleShot=True, interval=0)
        self._outline_timer.timeout.connect(self._show_outline)
        # Also tells when another program or a dialog comes to the front.
        QApplication.instance().focusWindowChanged.connect(self._show_outline_soon)
        for changed in (
            self.dock_manager.dockWidgetAdded,
            self.dock_manager.dockWidgetRemoved,
            self.dock_manager.dockAreasAdded,
            self.dock_manager.dockAreasRemoved,
        ):
            changed.connect(self._refresh_tab_list_soon)
            changed.connect(lambda *_: self._keyboard_timer.start())
        self.dock_manager.focusedDockWidgetChanged.connect(self._refresh_tab_list_soon)
        self._create_tab_list()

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
            "move_tab": partial(self._show_menu, self._create_move_menu),
            "detach_tab": self.detach_current_tab,
            "detach_group": partial(self._on_group, self._detach_group),
            "tab_list": self.toggle_tab_list,
            "tab_position": partial(self._show_menu, self._create_position_menu),
            "color_scheme": self._show_schemes,
            "zoom_in": partial(self._zoom, 1),
            "zoom_out": partial(self._zoom, -1),
            "zoom_reset": partial(self._zoom, 0),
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
        self._commands["tab_list"].setCheckable(True)
        app_menu = QMenu(self)
        # The settings are also here because their button can be removed, and the position of
        # the tabs because both these and the tab list can be hidden, with their menus.
        for command in (
            "rename_window", "sessions", "reopen_elevated", "tab_list", "tab_position",
            "color_scheme", "settings",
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

    def _create_tab_list(self) -> None:
        self.tab_list = listed = TabList(self._create_drag_preview)
        listed.chosen.connect(self._on_listed_chosen)
        listed.close_requested.connect(lambda pane: self._pane(pane).requestCloseDockWidget())
        listed.clicked_specially.connect(self._on_list_clicked)
        listed.menu_requested.connect(self._show_list_menu)
        listed.moved.connect(self._move_in_list)
        listed.dropped.connect(self._on_listed_chosen)
        # A docking pane like the others, to be moved like them. Its tab is its heading.
        self._list_dock = dock = ads.CDockWidget(self.dock_manager, tr("Tab list"))
        dock.setObjectName("tab-list")
        dock.setWidget(listed, ads.CDockWidget.ForceNoScrollArea)
        dock.setFeature(ads.CDockWidget.DockWidgetFocusable, False)
        dock.setFeature(ads.CDockWidget.CustomCloseHandling, True)
        dock.closeRequested.connect(self.toggle_tab_list)
        dock.topLevelChanged.connect(self._refresh_tab_list_soon)
        self._list_tab = dock.tabWidget()
        self._list_tab.setObjectName("listHeading")  # For the style.
        # Not hidden, as the library would show it again.
        self._list_tab.findChild(QAbstractButton, "tabCloseButton").setFixedSize(0, 0)
        self._list_tab.installEventFilter(self)
        self._list_side = ads.LeftDockWidgetArea  # Where it is, seen from the panes.
        self._list_spot: tuple | None = None  # To notice when it is somewhere else.
        self.dock_manager.addDockWidget(ads.LeftDockWidgetArea, dock)
        dock.toggleView(False)

    def _refresh_tab_list_soon(self, *_) -> None:
        if not self._closing:
            self._list_timer.start()

    def _refresh_tab_list(self) -> None:
        if self._closing:
            return
        self._arrange_list()
        self._place_all_tabs()
        if self._list_dock.isClosed():
            return
        focused = self.focused_pane()
        self.tab_list.show_groups([
            [
                Entry(
                    dock.objectName(), dock.windowTitle(), dock.icon(),
                    dock.isCurrentTab(), dock is focused,
                )
                for dock in group
            ]
            for group in self._groups()
        ], self.manager.appearance.tabs)  # fmt: skip

    def _show_outline_soon(self, *_) -> None:
        if not self._closing:
            self._outline_timer.start()

    def _show_outline(self) -> None:
        """Draw a line around the pane in use and its tab."""
        if self._closing:
            return
        outlined = self._pane_to_outline()
        for dock in self._docks():
            is_outlined = dock is outlined
            if is_outlined or dock.tabWidget().property("outlined"):
                self._set_for_style(dock.tabWidget(), "outlined", is_outlined)
            dock.widget().show_outline(self._outline_of(dock) if is_outlined else None)

    def _pane_to_outline(self) -> ads.CDockWidget | None:
        """The one that gets what is typed, if the window shows others to tell it from."""
        if not self.appearance.has_outline:
            return None
        active = QApplication.activeWindow()
        dialog = QApplication.activeModalWidget()
        if dialog and dialog is active and dialog.parent() is self:
            # Typing goes on there afterwards. In the settings, it shows what is chosen.
            used = self.focused_pane()
            active = used.window() if used else None
        shown = [dock for dock in self._docks() if dock.isCurrentTab() and dock.window() is active]
        return max(shown, key=_last_use) if len(shown) > 1 else None

    def _outline_of(self, dock: ads.CDockWidget) -> Outline:
        area, terminal, tab = dock.dockAreaWidget(), dock.widget(), dock.tabWidget()
        bar = area.titleBar()
        if bar.height() == 0:
            return Outline(self.colors.accent)
        start = tab.mapTo(area, QPoint()).x()
        end = start + tab.width()
        # Of many tabs, this one can be out of sight.
        tabs = bar.tabBar()
        first = tabs.mapTo(area, QPoint()).x()
        start, end = max(start, first), min(end, first + tabs.width())
        left = terminal.mapTo(area, QPoint()).x()
        return Outline(self.colors.accent, tab.property("edge"), (start - left, end - left))

    def _arrange_list(self) -> None:
        """Keep the list in a place of its own, and in its size when others come and go."""
        dock = self._list_dock
        area = dock.dockAreaWidget()
        if area is None:
            return
        if self._docks_in(area):  # Dropped among the tabs of panes: it goes beside them.
            self.dock_manager.addDockWidget(ads.LeftDockWidgetArea, dock, area)
            area = dock.dockAreaWidget()
        area.setAllowedAreas(ads.OuterDockAreas)  # No panes as tabs with it.
        if dock.isClosed() and (window := dock.floatingDockContainer()):
            if not any(pane.floatingDockContainer() is window for pane in self._docks()):
                window.hide()  # The last pane was moved. The library only looks at closed ones.
        splitter = None if dock.isInFloatingContainer() else self._splitter_of(area)
        if splitter is None or splitter.count() < 2 or dock.isClosed():
            self._list_spot = None
            return
        index, sizes = splitter.indexOf(area), splitter.sizes()
        is_beside = splitter.orientation() == Qt.Orientation.Horizontal
        if is_beside:
            sides = ads.LeftDockWidgetArea, ads.RightDockWidgetArea
        else:
            sides = ads.TopDockWidgetArea, ads.BottomDockWidgetArea
        self._list_side = sides[index > 0]
        if self._closing or not self.isVisible():
            return
        splitter.installEventFilter(self)  # Has no effect if repeated.
        for n in range(len(sizes)):  # See `_keep_list_size`. It would spoil new splits.
            splitter.setStretchFactor(n, 0)
        splitter.setSizes(sizes)  # Or else it goes back to those from before.
        # By their addresses, to keep nothing of what the library may delete.
        beside = [getCppPointer(splitter.widget(n))[0] for n in range(len(sizes))]
        spot = is_beside, index, beside
        if spot != self._list_spot:
            self._list_spot = spot
            size = self._list_width if is_beside else self._list_height
            total = sum(sizes)
            others, room = total - sizes[index] or 1, max(1, total - size)
            splitter.setSizes([
                size if n == index else round(old * room / others) for n, old in enumerate(sizes)
            ])  # fmt: skip
        elif is_beside:
            self._list_width = sizes[index]
        else:
            self._list_height = sizes[index]

    def _splitter_of(self, area: ads.CDockAreaWidget) -> QSplitter | None:
        splitters = self.findChildren(QSplitter)
        return next((each for each in splitters if each.indexOf(area) >= 0), None)

    def _keep_list_size(self, splitter: QSplitter) -> None:
        """Called before the splitter shares out a new size: only the panes change theirs,
        in proportion."""
        area = self._list_dock.dockAreaWidget()
        index = splitter.indexOf(area) if area else -1
        if index >= 0 and self._list_spot:
            sizes = splitter.sizes()
            scale = 255 / max(1, *sizes)  # The largest factor there is.
            for n, size in enumerate(sizes):
                splitter.setStretchFactor(n, 0 if n == index else max(1, round(size * scale)))

    def _groups(self) -> list[list[ads.CDockWidget]]:
        """The panes by the place they share, from top to bottom and from left to right, and
        those in detached windows last."""
        groups: dict[ads.CDockAreaWidget, list[ads.CDockWidget]] = {}
        windows: list[ads.CFloatingDockContainer | None] = [None]  # First the main one.
        places = {}
        for dock in self._docks():
            if (area := dock.dockAreaWidget()) is None:
                continue
            groups.setdefault(area, []).append(dock)
            if (window := dock.floatingDockContainer()) not in windows:
                windows.append(window)
            corner = area.mapToGlobal(QPoint())
            places[area] = windows.index(window), corner.y(), corner.x()
        return [sorted(groups[area], key=area.index) for area in sorted(groups, key=places.get)]

    def _pane(self, name: str) -> ads.CDockWidget:
        return self.dock_manager.findDockWidget(name)

    def _on_listed_chosen(self, pane: str) -> None:
        dock = self._pane(pane)
        dock.setAsCurrentTab()
        self._activate_pane(dock)

    def _on_list_clicked(self, pane: str, click: str) -> None:
        if pane:
            self._on_tab_clicked(self._pane(pane), click)
        else:
            focused = self.focused_pane()
            self._do_on_bar(click, focused.dockAreaWidget() if focused else None)

    def _show_list_menu(self, pane: str, position: QPoint) -> None:
        self._create_tab_menu(self._pane(pane).tabWidget()).popup(position)

    def _create_drag_preview(self, pane: str) -> ads.CFloatingDragPreview:
        """What the library shows when a tab is dragged, with the same places to drop it."""
        dock = self._pane(pane)
        preview = ads.CFloatingDragPreview(dock)
        size = dock.dockAreaWidget().size()
        preview.startFloating(QPoint(20, 10), size, ads.DraggingFloatingWidget, self.tab_list)
        return preview

    def _move_in_list(self, pane: str, beside: str, index: int) -> None:
        """Move the pane to the group of the other one, as the tab with this index."""
        dock, area = self._pane(pane), self._pane(beside).dockAreaWidget()
        if dock.dockAreaWidget() is area:
            old = area.index(dock)
            index -= index > old  # It leaves its own place.
            if index == old:
                return
        self.dock_manager.addDockWidget(ads.CenterDockWidgetArea, dock, area, index)
        self._on_listed_chosen(pane)

    def _on_area_created(self, area: ads.CDockAreaWidget) -> None:
        bar = area.titleBar()
        bar.installEventFilter(self)
        area.installEventFilter(self)
        theme.refresh_dock_icons(bar, self.colors)  # The library has those in use.
        # The button appears when titles are cut off. If it took its room from the tabs only
        # then, nearly fitting ones would make it come and go forever.
        button = bar.findChild(QAbstractButton, "tabsMenuButton")
        policy = button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        button.setSizePolicy(policy)
        self._show_bar(area, self.manager.appearance.tabs.position)  # Has no panes yet.
        area.currentChanged.connect(self._refresh_tab_list_soon)
        for changed in (bar.tabBar().tabMoved, bar.tabBar().tabInserted):
            changed.connect(self._refresh_tab_list_soon)
        bar.tabBar().horizontalScrollBar().valueChanged.connect(self._show_outline_soon)
        self._refresh_tab_list_soon()

    def _place_all_tabs(self) -> None:
        areas = {dock.dockAreaWidget() for dock in (*self._docks(), self._list_dock)}
        for area in areas - {None}:
            self._place_tabs(area)

    def _place_tabs(self, area: ads.CDockAreaWidget) -> None:
        """Put the tabs above or below their panes, or hide them. Those of a group are all
        at the same place: a pane added to the group takes that over, and one that leaves
        brings it along."""
        default = self.manager.appearance.tabs.position
        if area is self._list_dock.dockAreaWidget():
            # Always shown, since the list is moved by its heading.
            self._show_bar(area, "top" if default == "none" else default, [self._list_tab])
            return
        docks = self._docks_in(area)
        position = area.property(_POSITION)
        if position is None:  # A new group.
            position = docks[0].widget().tab_position
            area.setProperty(_POSITION, position)
        for dock in docks:
            dock.widget().tab_position = position
        self._show_bar(area, position or default, [dock.tabWidget() for dock in docks])
        self._show_outline_soon()

    def _show_bar(
        self, area: ads.CDockAreaWidget, position: str, tabs: Iterable[ads.CDockWidgetTab] = ()
    ) -> None:
        is_below = position == "bottom"
        directions = QBoxLayout.Direction
        area.layout().setDirection(
            directions.BottomToTop if is_below else directions.TopToBottom
        )
        # Not hidden, as the library would show it again.
        area.titleBar().setMaximumHeight(0 if position == "none" else QWIDGETSIZE_MAX)
        edge = "bottom" if is_below else "top"
        for tab in tabs:
            self._set_for_style(tab, "edge", edge)

    @staticmethod
    def _set_for_style(tab: ads.CDockWidgetTab, name: str, value: str | bool) -> None:
        """Set a property that the style of the tabs asks for."""
        if tab.property(name) != value:
            tab.setProperty(name, value)
            tab.updateStyle()
            # Or else its text would stay as far from the old edge.
            QApplication.sendEvent(tab, QEvent(QEvent.Type.StyleChange))

    def set_tab_position(self, dock: ads.CDockWidget, position: str) -> None:
        """Set where the tabs of the pane's group are, or with "" follow the settings."""
        if dock in self._docks():  # Its shell may have ended meanwhile.
            area = dock.dockAreaWidget()
            area.setProperty(_POSITION, position)
            self._place_tabs(area)

    def _on_floating_created(self, floating: ads.CFloatingDockContainer) -> None:
        set_caption_color(int(floating.winId()), self.colors.chrome)
        floating.addActions(self.actions())  # The shortcuts.
        floating.installEventFilter(self)
        self._refresh_tab_list_soon()
        self._keyboard_timer.start()  # That of the tab list has no use for it.
        if self.manager.is_elevated:
            # The library sets the title to that of the tab, now and later.
            floating.windowTitleChanged.connect(
                lambda title: floating.setWindowTitle(_elevated_title(title))
            )

    def show_appearance(self, appearance: Appearance) -> None:
        """Take over the appearance, except for the colors and the tab list if the window
        has its own. `theme` has the others and the font already."""
        # Of the app, and by that of the native title bars.
        is_app_dark = is_dark(appearance.color_scheme)
        scheme = self.color_scheme or appearance.color_scheme
        tabs = appearance.tabs
        if self.has_list is not None:
            tabs = replace(tabs, has_list=self.has_list)
        self.appearance = appearance = replace(appearance, color_scheme=scheme, tabs=tabs)
        for terminal in self.terminals():
            terminal.set_appearance(appearance)
        self._show_outline_soon()
        style = (
            self.color_scheme, scheme, is_app_dark, appearance.tabs, appearance.ui_font_family,
        )  # fmt: skip
        if style == self._shown_style:
            return
        self._shown_style = style
        self.colors = self.tab_list.colors = theme.Colors.of(scheme)
        if self.color_scheme:
            self.setStyleSheet(theme.own_style(self.colors))
        elif self.styleSheet():
            self.setStyleSheet("")
        self._show_tab_list(appearance.tabs.has_list)
        # When the app turns from light to dark or back, the docking library loads its
        # own style in an event posted to the window: let it, before setting ours.
        if handle := self.windowHandle():
            QCoreApplication.sendPostedEvents(handle)
        self.dock_manager.setStyleSheet(theme.dock_style(appearance.tabs, self.colors))
        self._color_captions()
        # Once more: Qt makes all of them light or dark as the app, in a later event.
        QTimer.singleShot(0, self, self._color_captions)
        theme.refresh_dock_icons(self.dock_manager, self.colors)
        for dock in (*self._docks(), self._list_dock):
            tab = dock.tabWidget()
            tab.setActiveTab(tab.isActiveTab())  # Has it look at the library's flags.
            self._show_close_button(tab, tab.underMouse())
        self._place_all_tabs()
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

    def toggle_tab_list(self) -> None:
        """Show or hide it in this window only."""
        is_shown = not self.appearance.tabs.has_list
        # Follows the settings again once it is as they say.
        is_default = is_shown == self.manager.appearance.tabs.has_list
        self.has_list = None if is_default else is_shown
        self.show_appearance(self.manager.appearance)
        if self._list_dock.isInFloatingContainer() and (focused := self.focused_pane()):
            # Its window has come to the front, or has gone from there.
            QTimer.singleShot(0, focused, lambda: self._activate_pane(focused))

    def _show_tab_list(self, is_shown: bool) -> None:
        self._commands["tab_list"].setChecked(is_shown)
        if self._list_dock.isClosed() == is_shown:
            self._save_list_width()
            self._list_spot = None
            self._list_dock.toggleView(is_shown)
            self._keyboard_timer.start()  # A window of its own would get it.
        self._refresh_tab_list_soon()

    def _save_list_width(self) -> None:
        """For the next new window."""
        if not self._list_dock.isClosed():
            with suppress(OSError):  # Not worth a message.
                settings.update({settings.TAB_LIST_WIDTH: self._list_width})

    def show_shortcuts(self, shortcuts: dict[str, QKeySequence]) -> None:
        for command, keys in shortcuts.items():
            action = self._commands[command]
            action.setShortcuts(alternatives(keys, shortcuts.values()))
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
        if save_settings(self, toolbar.to_settings(left, self.manager.profiles)):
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
        see `shells_with_claude`. `step` is that of the turning icons."""
        for dock in self._docks():
            terminal = dock.widget()
            status = shells.get(terminal.session.pid)
            if status != terminal.claude_status:
                terminal.set_claude_status(status)
                self._show_icon(dock, step)

    def turn_icons(self, step: int) -> None:
        for dock in self._docks():
            if dock.widget().claude_status in ("busy", "shell"):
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
                icon = theme.background_icon(step)
            case _:
                icon = theme.icon("claude")
        dock.setIcon(icon)
        self.tab_list.show_icon(dock.objectName(), icon)

    def focused_pane(self) -> ads.CDockWidget | None:
        """The pane used last in this window."""
        return max(self._docks(), key=_last_use, default=None)

    @staticmethod
    def _mark_used(dock: ads.CDockWidget) -> None:
        """Make it the pane used last."""
        dock.widget().last_use = next(_uses)

    def _return_keyboard(self) -> None:
        """Have the pane used last in each window get what is typed there. The library takes
        the keyboard from panes that it moves, and leaves it to a tab or the tab list."""
        if self._closing:
            return
        if QApplication.mouseButtons() or QApplication.activePopupWidget():
            self._keyboard_timer.start()  # Once the user is done with that.
            return
        shown = sorted((dock for dock in self._docks() if dock.isCurrentTab()), key=_last_use)
        windows = {dock.window(): dock for dock in shown}  # The one used last remains.
        # Not asking which widget has it: that would make the terminal a child of the window
        # for PySide (see `_docks`).
        for dock in windows.values():
            dock.widget().focus_terminal()
        active, floating = QApplication.activeWindow(), self.dock_manager.floatingWidgets()
        # A detached window is only hidden, not gone, if the hidden tab list is in it too.
        is_left_behind = any(is_active_but_hidden(window) for window in floating)
        if active in windows:
            self._mark_used(windows[active])  # Not told by the library if it chose the same one.
            self._show_outline_soon()
        elif shown and (is_left_behind or active in (self, *floating)):
            self._activate_pane(shown[-1])  # Without panes, that one has no use for it.
        elif is_left_behind:
            self.activateWindow()

    # PySide makes what a method of the library returns a child of the object asked. Asking
    # a child for what it is in would make the two each other's children, which can crash
    # when the garbage collector finds them (seen on macOS). So these start from the dock
    # manager, and nothing calls CDockAreaWidget.dockWidgets(),
    # CDockAreaTitleBar.dockAreaWidget() and the like.

    def _docks(self) -> list[ads.CDockWidget]:
        """The panes, without the tab list."""
        docks = self.dock_manager.dockWidgetsMap().values()
        return [dock for dock in docks if dock is not self._list_dock]

    def _docks_in(self, area: ads.CDockAreaWidget) -> list[ads.CDockWidget]:
        """In the order of the tabs."""
        docks = [dock for dock in self._docks() if dock.dockAreaWidget() is area]
        return sorted(docks, key=area.index)

    def _shown_in(self, area: ads.CDockAreaWidget) -> ads.CDockWidget | None:
        return next((dock for dock in self._docks_in(area) if dock.isCurrentTab()), None)

    def _area_of(self, bar: ads.CDockAreaTitleBar) -> ads.CDockAreaWidget:
        areas = (dock.dockAreaWidget() for dock in self._docks())
        return next(area for area in areas if area and area.titleBar() is bar)

    def _is_list_bar(self, bar: ads.CDockAreaTitleBar) -> bool:
        area = self._list_dock.dockAreaWidget()
        return bool(area) and area.titleBar() is bar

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
        folder: str | None = None,
        is_detached: bool = False,
    ) -> ads.CDockWidget:
        """Open a pane next to the current one, or as a tab for the center area. The
        current one is the focused pane, or the one shown in `beside`.

        Without a `profile`, it runs the same shell as the current pane, or for a tab the
        default one if the settings say so. Without a `folder`, it starts in that of the
        shell. If it `is_detached`, it gets a window of its own.
        """
        current = self._shown_in(beside) if beside else self.focused_pane()
        if profile is None:
            is_tab = area == ads.CenterDockWidgetArea
            if current and not (is_tab and settings.get(settings.NEW_TAB_USES_DEFAULT, False)):
                profile = current.widget().profile
            else:
                profile = self.manager.profiles.default
        terminal = self._start_terminal(profile, folder=folder)
        title = self._unused_title(profile)
        return self._insert_pane(area, current, title, terminal, is_detached)

    def open_folder(self, folder: str, place: str) -> None:
        """Open a pane there, at one of `open_request.PLACES` in this window."""
        areas = {"right": ads.RightDockWidgetArea, "down": ads.BottomDockWidgetArea}
        area = areas.get(place, ads.CenterDockWidgetArea)
        dock = self.add_pane(area, folder=folder, is_detached=place == "float")
        QTimer.singleShot(0, dock, lambda: self._activate_pane(dock))

    def _insert_pane(
        self,
        area: ads.DockWidgetArea,
        current: ads.CDockWidget | None,
        title: str,
        terminal: TerminalWidget,
        is_detached: bool = False,
    ) -> ads.CDockWidget:
        used = self.dock_manager.dockWidgetsMap()
        number = next(n for n in count(1) if f"pane-{n}" not in used)
        dock = self._create_dock(f"pane-{number}", title, terminal)
        beside = current.dockAreaWidget() if current else None
        if is_detached:
            size = beside.size() if beside else self.size() / 2
            window = self.dock_manager.addDockWidgetFloating(dock)
            window.resize(size)
            window.move(self.frameGeometry().center() - window.rect().center())
        else:
            if not any(other.dockAreaWidget() for other in self._docks() if other is not dock):
                # The list may be alone in the window: the pane goes where others were.
                area = _OPPOSITE[self._list_side]
            self._split(area, dock, beside)
        self._place_tabs(dock.dockAreaWidget())
        dock.widget().focus_terminal()
        self._mark_used(dock)  # The library may tell only later.
        return dock

    def _split(
        self, side: ads.DockWidgetArea, dock: ads.CDockWidget, beside: ads.CDockAreaWidget | None
    ) -> None:
        """Dock the pane there. Next to the list, the library would give it most of the
        room, so then it gets as much as the panes there have on average."""
        listed = self._list_dock.dockAreaWidget()
        splitter = self._splitter_of(beside) if beside else None
        if splitter is None or self._list_dock.isClosed() or splitter.indexOf(listed) < 0:
            self.dock_manager.addDockWidget(side, dock, beside)
        else:
            old = splitter.sizes()
            fixed = splitter.indexOf(listed)
            panes = [size for n, size in enumerate(old) if n != fixed]
            self.dock_manager.addDockWidget(side, dock, beside)
            index = splitter.indexOf(dock.dockAreaWidget())
            if index >= 0 and splitter.count() == len(old) + 1:
                old.insert(index, sum(panes) // len(panes))
                fixed += index <= fixed
                scale = (sum(panes) - splitter.handleWidth()) / max(1, sum(old) - old[fixed])
                splitter.setSizes([
                    size if n == fixed else round(size * scale) for n, size in enumerate(old)
                ])  # fmt: skip
        self._arrange_list()

    def reopen_pane(self, beside: ads.CDockAreaWidget | None = None) -> None:
        """Open the pane closed last again, with a new shell, as a tab next to the
        current one (as in `add_pane`)."""
        if not self._closed_panes:
            return
        pane = self._closed_panes.pop()
        profile = self.manager.profiles.find(pane.profile)
        if pane.command in self.manager.running_conversations():
            pane = replace(pane, command=None)
        terminal = self._start_terminal(profile, pane)
        current = self._shown_in(beside) if beside else self.focused_pane()
        title = self._title_from_elsewhere(pane.title, profile)
        self._insert_pane(ads.CenterDockWidgetArea, current, title, terminal)

    def move_pane(self, dock: ads.CDockWidget, target: MainWindow | None = None) -> None:
        """Move the pane to the other window, or to a new one, as a tab next to the
        current one there. Its shell goes on running. A window left empty closes."""
        if dock not in self._docks():
            return  # Its shell has ended, and closed it, while the menu was open.
        target = target or self.manager.create_window()
        title = dock.windowTitle()
        keep_until_destroyed(dock)
        with self._leaving(dock):
            terminal = dock.takeWidget()
            terminal.finished.disconnect()  # It would close the pane here.
            self.dock_manager.removeDockWidget(dock)
        dock.deleteLater()
        terminal.set_appearance(target.appearance)
        title = target._title_from_elsewhere(title, terminal.profile)
        target._insert_pane(ads.CenterDockWidgetArea, target.focused_pane(), title, terminal)
        target.show()
        if not self._docks():
            self.close()
        self.manager.bring_to_front(target)
        terminal.focus_terminal()

    @contextmanager
    def _leaving(self, dock: ads.CDockWidget) -> Iterator[None]:
        """For taking the pane away. The next one to use is the tab then shown in its place,
        or else the pane used before it."""
        group, last_use = dock.dockAreaWidget(), _last_use(dock)
        yield
        if shown := self._shown_in(group):
            shown.widget().last_use = max(_last_use(shown), last_use)
        self._return_keyboard()

    def _on_close_requested(self, dock: ads.CDockWidget) -> None:
        """Called when the user closes the pane. Those closed together, like the other
        tabs or a detached window, are confirmed together."""
        self._closing_panes.append(dock)
        if len(self._closing_panes) == 1:
            QTimer.singleShot(0, self, self._close_requested_panes)

    def _close_requested_panes(self) -> None:
        docks, self._closing_panes = self._closing_panes, []
        is_window, self._closes_detached = self._closes_detached, False
        if not docks or self._closing or not self.manager.may_close(self, docks, is_window):
            return
        for dock in docks:
            # Its shell may have ended meanwhile, which closes it too.
            if dock in self._docks():
                self._close_pane(dock)

    def _close_pane(self, dock: ads.CDockWidget) -> None:
        """Without asking the user, unlike `requestCloseDockWidget`."""
        with self._leaving(dock):
            dock.closeDockWidget()

    def _on_pane_closed(self, dock: ads.CDockWidget) -> None:
        """Called when the pane is gone from the layout, with its shell still there."""
        self.tab_list.cancel_drag(dock.objectName())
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
        if dock not in self._docks():
            return
        label = tr("Name of the tab (empty for the automatic one):")
        title = ask_text(self, label, dock.windowTitle())
        # The shell may have ended in the meantime, and closed the pane.
        if title is not None and dock in self._docks():
            dock.setWindowTitle(title or self._unused_title(dock.widget().profile, dock))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Sees the events of the tabs, of the bars they are on, of the docking areas, and of
        the detached windows."""
        if isinstance(watched, ads.CFloatingDockContainer):
            if event.type() == QEvent.Type.Close and not self._closing:
                # The library will now ask its panes to close, one after the other.
                self._closes_detached = True
                QTimer.singleShot(0, self, self._close_requested_panes)
            return False
        if isinstance(watched, ads.CDockAreaWidget):
            if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.ParentChange):
                self._refresh_tab_list_soon()  # The list has the order of the places.
            return False
        if isinstance(watched, QSplitter):
            if event.type() == QEvent.Type.Resize and not self._closing:
                self._keep_list_size(watched)
            return False
        if watched is self._list_tab:
            return False
        click = _click(watched, event)
        if not isinstance(watched, ads.CDockWidgetTab):
            if click and self._on_bar_clicked(watched, event, click):
                return True
            is_bar = isinstance(watched, ads.CDockAreaTitleBar)
            if is_bar and event.type() == QEvent.Type.ContextMenu:
                if self._is_list_bar(watched):
                    return True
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
        elif event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._show_outline_soon()  # It is open where the tab is.
        return super().eventFilter(watched, event)

    def _on_tab_clicked(self, dock: ads.CDockWidget, click: str) -> None:
        match self.manager.clicks[f"tab_{click}"]:
            case "rename":
                self.rename_pane(dock)
            case "close":
                dock.requestCloseDockWidget()
            case "detach":
                self._detach(dock)

    def _on_bar_clicked(self, watched: QWidget, event: QMouseEvent, click: str) -> bool:
        """Handle a click beside the tabs, or anywhere in a window without panes. False
        if it was somewhere else."""
        if isinstance(watched.childAt(event.position().toPoint()), QAbstractButton):
            return False
        area = None
        if isinstance(watched, ads.CDockAreaTitleBar):
            if self._is_list_bar(watched):
                return False
            area = self._area_of(watched)
        elif self._docks():
            return False
        self._do_on_bar(click, area)
        return True

    def _do_on_bar(self, click: str, area: ads.CDockAreaWidget | None) -> None:
        match self.manager.clicks[f"bar_{click}"]:
            case "new_tab":
                self.add_pane(ads.CenterDockWidgetArea, beside=area)
            case "reopen":
                self.reopen_pane(beside=area)
            case "detach_all" if area:
                self._detach_group(area)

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
        menu.insertMenu(first, self._create_position_menu(dock, menu))
        menu.insertSeparator(first)
        return menu

    def _create_bar_menu(self, group: ads.CDockAreaWidget) -> QMenu:
        """Instead of the library's, which does not close other groups if their panes are
        asked about first."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addMenu(self._create_position_menu(self._docks_in(group)[0], menu))
        menu.addSeparator()
        menu.addAction(tr("Detach group"), partial(self._detach_group, group))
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

    def _create_position_menu(self, dock: ads.CDockWidget, parent: QWidget) -> QMenu:
        """Where the tabs of the pane's group can be."""
        menu = QMenu(tr("Tab position"), parent)
        names = tab_positions()
        default = names[self.manager.appearance.tabs.position]
        same = tr("Same as in the settings ({name})").format(name=default)
        for position, name in {"": same, **names}.items():
            action = menu.addAction(name, partial(self.set_tab_position, dock, position))
            action.setCheckable(True)
            if position == dock.widget().tab_position:
                action.setChecked(True)
                action.setIcon(theme.icon("check", self.colors))  # Qt draws a coarse one.
        return menu

    def _start_terminal(
        self, profile: ShellProfile, pane: SavedPane | None = None, folder: str | None = None
    ) -> TerminalWidget:
        """With a new shell, which goes on where that of the saved pane was, if any, or
        starts in the `folder`."""
        terminal = self.manager.take_terminal(self.appearance)
        if pane:
            if pane.tab_position in TAB_POSITIONS:
                terminal.tab_position = pane.tab_position
            if pane.font_size in range(MIN_FONT_SIZE, MAX_FONT_SIZE + 1):
                terminal.set_font_size(pane.font_size)
            terminal.run(profile, pane.cwd, pane.command, pane.draft, pane.suggestion)
        else:
            terminal.run(profile, folder)
        return terminal

    def _create_dock(
        self, pane_id: str, title: str, terminal: TerminalWidget
    ) -> ads.CDockWidget:
        dock = ads.CDockWidget(self.dock_manager, title)
        dock.setObjectName(pane_id)
        dock.setWidget(terminal, ads.CDockWidget.ForceNoScrollArea)
        self._show_icon(dock, self.manager.turning_step)
        dock.setFeature(ads.CDockWidget.DockWidgetDeleteOnClose, True)
        dock.setFeature(ads.CDockWidget.CustomCloseHandling, True)
        dock.closeRequested.connect(partial(self._on_close_requested, dock))
        dock.tabWidget().installEventFilter(self)
        theme.refresh_dock_icons(dock.tabWidget(), self.colors)
        self._show_close_button(dock.tabWidget(), False)
        dock.closed.connect(partial(self._on_pane_closed, dock))
        dock.titleChanged.connect(self._refresh_tab_list_soon)
        dock.topLevelChanged.connect(self._refresh_tab_list_soon)
        terminal.finished.connect(lambda code: code == 0 and self._close_pane(dock))
        return dock

    def set_session(self, session: str | None, slot: int = 0, name: str = "") -> None:
        """Make this one of the windows of a named session, or of none."""
        self.session, self.slot = session, slot
        # Numbered like the tabs, to tell the windows apart.
        self._session_name = f"{name} ({slot + 1})" if slot else name
        self._update_title()

    def rename(self) -> None:
        name = ask_text(self, tr("Name of the window (may be empty):"), self.name)
        if name is not None:
            self.name = name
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
        """Reopen the saved panes, each with a new shell. To be shown right away: Qt forgets
        the size when a message of Windows comes first. `focus_restored` is to follow."""
        self.name = saved.name
        self._desktop = saved.desktop
        self._update_title()
        if saved.color_scheme in COLOR_SCHEMES:
            self.color_scheme = saved.color_scheme
        self.has_list = saved.has_list
        if saved.list_width > 0:
            self._list_width = max(saved.list_width, MIN_WIDTH)
        if saved.list_height > 0:
            self._list_height = saved.list_height
        self.show_appearance(self.manager.appearance)
        self.restoreGeometry(saved.geometry)
        for pane in saved.panes:
            profile = self.manager.profiles.find(pane.profile)
            terminal = self._start_terminal(profile, pane)
            dock = self._create_dock(pane.id, pane.title, terminal)
            self.dock_manager.addDockWidget(ads.RightDockWidgetArea, dock)
        # On failure the panes simply stay side by side as added above.
        if not self.dock_manager.restoreState(saved.dock_state):
            error_log.write("saved layout could not be applied")
        if self._list_dock.dockAreaWidget() is None:  # Saved before it was in the layout.
            self.dock_manager.addDockWidget(ads.LeftDockWidgetArea, self._list_dock)
            self._list_dock.toggleView(False)  # Its tab is hidden still, unlike the list.
        self._show_tab_list(self.appearance.tabs.has_list)
        for dock in self._docks():
            if dock.isClosed():  # Listed as a pane but absent from the layout.
                dock.toggleView(True)
        self._place_all_tabs()
        if focused := self.dock_manager.findDockWidget(saved.focused or ""):
            self._mark_used(focused)
            # When shown, the library focuses the one named in its layout, maybe another.
            self._is_restoring = True

    def focus_restored(self, is_activated: bool) -> None:
        """Give the keyboard to the pane used last, for when the user comes to the window if
        that is not to be activated."""

        def focus() -> None:
            self._is_restoring = False
            focused = self.focused_pane()
            if focused and is_activated:
                self._activate_pane(focused)
            elif focused:
                focused.widget().focus_terminal()
            elif is_activated:
                self.activateWindow()
            self._keyboard_timer.start()  # For the panes in other windows, detached ones.

        # Once the windows are shown, since the pane may be in a floating one.
        QTimer.singleShot(0, self, focus)

    @property
    def desktop(self) -> str:
        """The virtual desktop, the last one known: minimized windows, for example, may
        not have one."""
        self._desktop = virtual_desktops.desktop_of(int(self.winId())) or self._desktop
        return self._desktop

    @property
    def is_in_view(self) -> bool:
        return virtual_desktops.is_in_view(int(self.winId()))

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
            has_list=self.has_list,
            list_width=self._list_width,
            list_height=self._list_height,
            desktop=self.desktop,
        )

    @staticmethod
    def _saved_pane(dock: ads.CDockWidget, claude: dict[int, ClaudeSession]) -> SavedPane:
        terminal = dock.widget()
        if session := claude.get(terminal.session.pid):
            cwd, command = session.cwd, session.command
        else:
            cwd, command = terminal.cwd, terminal.pending_command()
        draft = suggestion = None
        if command and settings.get(settings.RESTORE_CLAUDE_INPUT, False):
            # Before its first message, what Claude Code suggests is only an example. While
            # it works, it shows something else there.
            can_suggest = command != "claude" and not (session and session.is_working)
            draft, suggestion = terminal.claude_input(can_suggest)
        return SavedPane(
            dock.objectName(), dock.windowTitle(), terminal.profile.name, cwd, command,
            draft, suggestion, terminal.tab_position, terminal.own_font_size,
        )  # fmt: skip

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
        if current := self.focused_pane():
            self._detach(current)

    # These do nothing with what is alone in a detached window already, but for the hidden
    # tab list, which would stay behind there.

    def _detach(self, dock: ads.CDockWidget) -> None:
        if not dock.isFloating():
            dock.setFloating()

    def _detach_group(self, group: ads.CDockAreaWidget) -> None:
        if not (group.isTopLevelArea() and self._shown_in(group).isInFloatingContainer()):
            group.setFloating()

    def _show_menu(self, create: Callable[[ads.CDockWidget, QWidget], QMenu], *_) -> None:
        """Show the menu that this makes for the current pane."""
        if current := self.focused_pane():
            menu = create(current, self)
            menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            # At the button, or with the keyboard shortcut in the pane.
            is_clicked = self.title_bar.underMouse()
            menu.popup(QCursor.pos() if is_clicked else current.mapToGlobal(QPoint(8, 8)))

    def _zoom(self, step: int, *_) -> None:
        """Change the font size of the current pane only, or with 0 go back to that from the
        settings."""
        if current := self.focused_pane():
            terminal = current.widget()
            terminal.change_font_size(step) if step else terminal.set_font_size(0)

    def _on_focus_changed(self, _old, new) -> None:
        # The library tells every window of the focused pane, wherever that is.
        if new and not self._is_restoring and new in self._docks():
            self._mark_used(new)
            new.widget().focus_terminal()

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
        self._save_list_width()
        self._closing = True
        self.manager.window_closing(self, requested)
        for terminal in self.terminals():
            terminal.shutdown()
        docks = self.dock_manager.dockWidgetsMap().values()
        keep_until_destroyed(self.dock_manager, *docks, *self.terminals(), self.tab_list)
        keep_until_destroyed(self)
        # Also closes floating windows, which would keep the app running.
        self.dock_manager.deleteLater()
        super().closeEvent(event)


def _last_use(dock: ads.CDockWidget) -> int:
    return dock.widget().last_use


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
