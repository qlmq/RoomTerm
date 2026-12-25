"""Toolbar and window buttons combined into one bar that replaces the title bar."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from roomterm import theme
from roomterm.i18n import tr

HEIGHT = 40
_SPACING = 2  # Between the buttons.


class TitleBar(QWidget):
    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self.setObjectName("titleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(HEIGHT)

        self._logo = _tool_button()
        self._logo.setObjectName("logo")
        self._logo.setIconSize(QSize(18, 18))
        self._logo.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._shield = QLabel()  # Not a button: the window can be dragged by it.
        self._shield.setContentsMargins(4, 0, 6, 0)
        self._shield.setToolTip(tr("The shells in this window have administrator rights"))
        self._shield.hide()
        self.toolbar = Toolbar()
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
        layout.addWidget(self.toolbar, 1)
        layout.addSpacing(6)
        for button in (self._minimize, self.maximize_button, self._close):
            layout.addWidget(button)
        self.refresh_icons(theme.colors())

    def refresh_icons(self, colors: theme.Colors) -> None:
        """Show the bar's own icons in these colors."""
        self._colors = colors  # For the icon that changes later.
        self._logo.setIcon(theme.icon("app", colors))
        self._shield.setPixmap(theme.icon("shield", colors).pixmap(16))
        self._minimize.setIcon(theme.icon("minimize", colors))
        self._close.setIcon(theme.icon("close", colors))
        self.toolbar.more.setIcon(theme.icon("tabs-menu", colors))
        self.update_maximize_icon()

    def show_shield(self) -> None:
        """Mark the window as one of the administrator."""
        self._shield.show()

    def set_app_menu(self, menu: QMenu) -> None:
        """Set the menu that a click on the logo opens."""
        self._logo.setMenu(menu)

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
        self.maximize_button.setIcon(theme.icon(name, self._colors))

    def place_below(self, action: QAction) -> QPoint:
        """The global position under its button, or under the logo if it has none now."""
        buttons = [item for item in self.toolbar.items if isinstance(item, QToolButton)]
        shown = (b for b in buttons if b.defaultAction() is action and b.isVisible())
        button = next(shown, self._logo)
        return button.mapToGlobal(QPoint(0, button.height() + 2))

    def _window_button(self, tooltip: str, handler) -> QToolButton:
        button = QToolButton()
        button.setIconSize(QSize(10, 10))
        button.setFixedSize(46, HEIGHT)
        button.setToolTip(tooltip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(lambda: handler())
        return button


class Toolbar(QWidget):
    """The part with the buttons that can be chosen. Those that there is no room for are in
    the menu of another button: first the ones before the last space, from its end."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.items: list[QWidget] = []
        self.more = _tool_button()
        self.more.setToolTip(tr("More buttons"))
        self.more.setObjectName("more")
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.more)
        menu.aboutToShow.connect(self._fill_menu)
        self.more.setMenu(menu)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(_SPACING)

    def set_items(self, items: list[QWidget]) -> None:
        """Replace all buttons and gaps by these new ones."""
        for old in self.items:
            old.hide()
            self._row.removeWidget(old)
            old.deleteLater()  # One may be handling a click right now.
        spaces = [item for item in items if item.objectName() == "space"]
        if not spaces:  # There must be something to drag the window by.
            spaces = [space()]
            items = [*items, *spaces]
        self.items = items
        self._row.removeWidget(self.more)
        for item in items:
            if item is spaces[-1]:
                self._row.addWidget(self.more)
            self._row.addWidget(item)
        self._end = items.index(spaces[-1])
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        def width(item: QWidget) -> int:
            return item.minimumWidth() + _SPACING

        missing = sum(map(width, self.items)) - _SPACING - self.width()
        hidden: list[QWidget] = []
        for item in (*self.items[: self._end][::-1], *self.items[self._end + 1 :][::-1]):
            if missing <= 0:
                break
            if not hidden:
                missing += width(self.more)
            hidden.append(item)
            missing -= width(item)
        for item in self.items:
            item.setVisible(item not in hidden)
        self.more.setVisible(bool(hidden))

    def _fill_menu(self) -> None:
        menu = self.more.menu()
        menu.clear()
        for item in self.items:
            if not item.isHidden():
                continue
            if not isinstance(item, QToolButton):
                menu.addSeparator()
            elif action := item.defaultAction():
                menu.addAction(action)
            else:
                name = item.toolTip().splitlines()[0].replace("&", "&&")
                menu.addAction(item.icon(), name, item.click)


def command_button(action: QAction, menu_requested) -> QToolButton:
    """`menu_requested` gets the global position of a right click."""
    button = _button_with_menu(menu_requested)
    button.setDefaultAction(action)
    return button


def shell_button(icon: QIcon, tooltip: str, clicked, menu_requested) -> QToolButton:
    """`menu_requested` gets the global position of a right click."""
    button = _button_with_menu(menu_requested)
    button.setIcon(icon)
    button.setToolTip(tooltip)
    button.clicked.connect(lambda: clicked())
    return button


def separator() -> QWidget:
    line = QFrame()
    line.setObjectName("separator")
    line.setFixedSize(13, 18)  # Most of it is the margin from the style.
    return line


def space() -> QWidget:
    """An empty part, which takes the room left and is to drag the window by."""
    result = QWidget()
    result.setObjectName("space")
    result.setMinimumWidth(60)
    result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return result


def _button_with_menu(menu_requested) -> QToolButton:
    button = _tool_button()
    button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    button.customContextMenuRequested.connect(
        lambda position: menu_requested(button.mapToGlobal(position))
    )
    return button


def _tool_button() -> QToolButton:
    button = QToolButton()
    button.setProperty("role", "tool")
    button.setFixedSize(32, 30)
    button.setIconSize(QSize(16, 16))
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Keep typing in the terminal.
    return button
