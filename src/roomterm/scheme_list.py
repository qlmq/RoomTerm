"""The color schemes to choose from, in the settings and at the button of the toolbar."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from roomterm import theme
from roomterm.appearance import COLOR_SCHEMES, Appearance, is_dark
from roomterm.i18n import tr

# Restyling the windows takes a moment: not for each row passed by a held key.
STYLE_DELAY_MS = 80
_POPUP_SIZE = QSize(330, 440)


class SchemeList(QListWidget):
    def __init__(self, chosen: str, default: str | None = None) -> None:
        """With `default`, there is also a row for using that one, which stands for ""."""
        super().__init__()
        self.setObjectName("schemes")
        self.setIconSize(theme.SCHEME_ICON_SIZE)
        if default:
            self._add_row(tr("Same as in the settings ({name})").format(name=default), default, "")
        self._add(tr("Dark"), [name for name in COLOR_SCHEMES if is_dark(name)])
        self._add(tr("Light"), [name for name in COLOR_SCHEMES if not is_dark(name)])
        for row in range(self.count()):
            if self.item(row).data(Qt.ItemDataRole.UserRole) == chosen:
                self.setCurrentRow(row)

    def scheme(self) -> str:
        return self.currentItem().data(Qt.ItemDataRole.UserRole)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.scrollToItem(self.currentItem(), QListWidget.ScrollHint.PositionAtCenter)

    def _add(self, heading: str, names: list[str]) -> None:
        QListWidgetItem(heading, self).setFlags(Qt.ItemFlag.NoItemFlags)
        default = Appearance().color_scheme
        for name in sorted(names, key=lambda name: (name != default, name)):
            text = tr("{name} (default)").format(name=name) if name == default else name
            self._add_row(text, name, name)

    def _add_row(self, text: str, scheme: str, value: str) -> None:
        item = QListWidgetItem(theme.scheme_icon(COLOR_SCHEMES[scheme]), text, self)
        item.setData(Qt.ItemDataRole.UserRole, value)
        item.setSizeHint(QSize(0, 28))


class SchemePopup(QFrame):
    """Shows each scheme on its window as soon as it is chosen, and stays open to try others.
    Return or a click elsewhere keeps the last one, Esc goes back to the first."""

    tried = Signal(str)  # Or "" for that from the settings.
    kept = Signal(str)  # When it closes, if it is another one than before.

    def __init__(self, parent: QWidget, chosen: str, default: str) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # For round corners.
        self._before = self._shown = chosen
        self._is_done = False
        self.list = SchemeList(chosen, default)
        self.list.installEventFilter(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.list)
        self.setFocusProxy(self.list)
        self._timer = QTimer(self, singleShot=True, interval=STYLE_DELAY_MS)
        self._timer.timeout.connect(self._try)
        self.list.currentRowChanged.connect(self._timer.start)

    def show_colors(self, colors: theme.Colors) -> None:
        self.setStyleSheet(theme.schemes_style(colors) + theme.scroll_bar_style(colors))

    def open_at(self, corner: QPoint) -> None:
        """At this global position, or more to the left to stay inside the window."""
        window = self.parentWidget()
        room = window.screen().availableGeometry()
        end = window.mapToGlobal(QPoint(window.width() - 8, 0)).x()
        self.resize(_POPUP_SIZE.boundedTo(room.size()))
        x = max(room.left(), min(corner.x(), min(end, room.right()) - self.width()))
        y = max(room.top(), min(corner.y(), room.bottom() - self.height()))
        self.move(x, y)
        self.show()
        self.list.setFocus()

    def eventFilter(self, _list, event) -> bool:
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self._finish(self._before)
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.close()
                return True
        return False

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._finish(self.list.scheme())

    def _try(self, scheme: str | None = None) -> None:
        if scheme is None:
            scheme = self.list.scheme()
        if scheme != self._shown:
            self._shown = scheme
            self.tried.emit(scheme)

    def _finish(self, scheme: str) -> None:
        if self._is_done:
            return
        self._is_done = True
        self._timer.stop()
        self._try(scheme)
        if scheme != self._before:
            self.kept.emit(scheme)
        self.close()
