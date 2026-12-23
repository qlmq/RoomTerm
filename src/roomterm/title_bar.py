"""Toolbar and window buttons combined into one bar that replaces the title bar."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QToolButton, QWidget

from roomterm import theme
from roomterm.i18n import tr

HEIGHT = 40


class TitleBar(QWidget):
    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self.setObjectName("titleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(HEIGHT)

        self._logo = self._tool_button()
        self._logo.setObjectName("logo")
        self._logo.setIconSize(QSize(18, 18))
        self._logo.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._shield = QLabel()  # Not a button: the window can be dragged by it.
        self._shield.setContentsMargins(4, 0, 6, 0)
        self._shield.setToolTip(tr("The shells in this window have administrator rights"))
        self._shield.hide()
        self._shells = QHBoxLayout()
        self._tools = QHBoxLayout()
        for group in (self._shells, self._tools):
            group.setSpacing(2)
        separator = QFrame()
        separator.setObjectName("separator")
        separator.setFixedSize(1, 18)
        self._minimize = self._window_button(tr("Minimize"), window.showMinimized)
        # No tooltip: Windows shows its snap layouts here.
        self.maximize_button = self._window_button("", self.toggle_maximized)
        self._close = self._window_button(tr("Close"), window.close)
        self._close.setObjectName("closeButton")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._logo)
        layout.addWidget(self._shield)
        layout.addSpacing(3)
        layout.addLayout(self._shells)
        layout.addSpacing(6)
        layout.addWidget(separator)
        layout.addSpacing(6)
        layout.addLayout(self._tools)
        # Always leave some empty bar to drag the window by.
        layout.addSpacing(60)
        layout.addStretch()
        self._settings = self._tool_button()
        layout.addWidget(self._settings)
        layout.addSpacing(6)
        for button in (self._minimize, self.maximize_button, self._close):
            layout.addWidget(button)
        self.refresh_icons()

    def refresh_icons(self) -> None:
        """Take the bar's own icons from the theme again after it changed."""
        self._logo.setIcon(theme.logo())
        self._shield.setPixmap(theme.icon("shield").pixmap(16))
        self._minimize.setIcon(theme.icon("minimize"))
        self._close.setIcon(theme.icon("close"))
        self.update_maximize_icon()

    def show_shield(self) -> None:
        """Mark the window as one of the administrator."""
        self._shield.show()

    def set_app_menu(self, menu: QMenu) -> None:
        """Set the menu that a click on the logo opens."""
        self._logo.setMenu(menu)

    def add_tool(self, action: QAction) -> None:
        button = self._tool_button()
        button.setDefaultAction(action)
        self._tools.addWidget(button)

    def set_settings_action(self, action: QAction) -> None:
        self._settings.setDefaultAction(action)

    def clear_shells(self) -> None:
        while item := self._shells.takeAt(0):
            item.widget().hide()
            item.widget().deleteLater()  # One may be handling a click right now.

    def add_shell(self, icon: QIcon, tooltip: str, clicked, menu_requested) -> None:
        """Add a button; `menu_requested` gets the global position of a right click."""
        button = self._tool_button()
        button.setIcon(icon)
        button.setToolTip(tooltip)
        button.clicked.connect(lambda: clicked())
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(
            lambda position: menu_requested(button.mapToGlobal(position))
        )
        self._shells.addWidget(button)

    @staticmethod
    def _tool_button() -> QToolButton:
        button = QToolButton()
        button.setProperty("role", "tool")
        button.setFixedSize(32, 30)
        button.setIconSize(QSize(16, 16))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Keep typing in the terminal.
        return button

    def is_draggable_at(self, position: QPoint) -> bool:
        """Whether this spot is empty bar rather than a button."""
        return self.rect().contains(position) and not isinstance(
            self.childAt(position), QToolButton
        )

    def is_maximize_button_at(self, position: QPoint) -> bool:
        return self.maximize_button.geometry().contains(position)

    def set_maximize_hovered(self, hovered: bool) -> None:
        button = self.maximize_button
        if bool(button.property("hovered")) != hovered:
            button.setProperty("hovered", hovered)
            button.style().unpolish(button)
            button.style().polish(button)

    def toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def update_maximize_icon(self) -> None:
        name = "restore" if self._window.isMaximized() else "maximize"
        self.maximize_button.setIcon(theme.icon(name))

    def _window_button(self, tooltip: str, handler) -> QToolButton:
        button = QToolButton()
        button.setIconSize(QSize(10, 10))
        button.setFixedSize(46, HEIGHT)
        button.setToolTip(tooltip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(lambda: handler())
        return button
