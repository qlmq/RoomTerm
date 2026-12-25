"""The list of all panes of a window: to choose, close, sort and move them, also where the
tabs are hidden."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import PySide6QtAds as ads
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QListWidget,
    QListWidgetItem,
    QStyledItemDelegate,
)

from roomterm import theme
from roomterm.appearance import TabStyle
from roomterm.lifetime import keep_until_destroyed

MIN_WIDTH, DEFAULT_WIDTH, DEFAULT_HEIGHT = 110, 200, 160
_GAP = 9  # Between groups, with a line in it.
_ICON = 16
_ROLE = Qt.ItemDataRole.UserRole


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    icon: QIcon | None
    is_shown: bool  # The one of its group that is in front.
    is_focused: bool


@dataclass(frozen=True)
class _Place:
    """Where a pane would go: beside this one, as the tab with this index."""

    beside: str
    index: int
    y: int  # Of the line that shows it.


class TabList(QListWidget):
    """Panes are known by their IDs here."""

    chosen = Signal(str)
    clicked_specially = Signal(str, str)  # The pane, or "" for none, and as in `clicks`.
    close_requested = Signal(str)
    menu_requested = Signal(str, QPoint)
    moved = Signal(str, str, int)  # To beside the second one, as the tab with this index.
    dropped = Signal(str)  # On the panes, or outside.

    def __init__(self, preview_of: Callable[[str], ads.CFloatingDragPreview]) -> None:
        """`preview_of` makes what is dragged around for a pane, as when dragging its tab."""
        super().__init__()
        self._preview_of = preview_of
        self._groups: list[list[Entry]] = []
        self._content: tuple | None = None  # To make the rows anew only for changes.
        self.tabs = TabStyle()
        self.colors = theme.colors()
        self._pressed = ""
        self._pressed_at = QPoint()
        self._preview: ads.CFloatingDragPreview | None = None
        self._dragged = ""
        self._place: _Place | None = None
        self.setObjectName("tabList")
        self.setMinimumWidth(MIN_WIDTH)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Keep typing in the terminal.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setItemDelegate(_Delegate(self))

    def show_groups(self, groups: list[list[Entry]], tabs: TabStyle) -> None:
        """Show these, each group being the tabs of one place."""
        font = theme.tab_font(tabs)
        content = [[replace(entry, icon=None) for entry in group] for group in groups], tabs, font
        if content == self._content:
            self.viewport().update()  # The colors may be others.
            return
        self._content = content
        position = self.verticalScrollBar().value()
        focused = [entry.id for group in self._groups for entry in group if entry.is_focused]
        self._groups, self.tabs = groups, tabs
        self.setFont(font)
        height = max(tabs.height, QFontMetrics(font).height() + 8)
        self.clear()
        for number, group in enumerate(groups):
            if number:
                gap = QListWidgetItem(self)
                gap.setFlags(Qt.ItemFlag.NoItemFlags)
                gap.setSizeHint(QSize(0, _GAP))
            for entry in group:
                item = QListWidgetItem(entry.title, self)
                item.setData(_ROLE, entry)
                item.setToolTip(entry.title)
                item.setSizeHint(QSize(0, height))
        self.doItemsLayout()
        self.verticalScrollBar().setValue(position)
        for row in range(self.count()):
            entry = self.item(row).data(_ROLE)
            if entry and entry.is_focused and [entry.id] != focused:
                self.scrollToItem(self.item(row))

    def show_icon(self, pane: str, icon: QIcon) -> None:
        """Change only that, which may happen many times a second."""
        for row in range(self.count()):
            entry = self.item(row).data(_ROLE)
            if entry and entry.id == pane:
                self.item(row).setData(_ROLE, replace(entry, icon=icon))

    def close_rect(self, rect: QRect) -> QRect:
        """Where the close button is in the row with this rectangle."""
        size = 20
        return QRect(rect.right() - size - 4, rect.center().y() - size // 2 + 1, size, size)

    def cancel_drag(self, pane: str) -> None:
        """Called when the pane goes away."""
        if pane == self._dragged and self._preview:
            self._end_drag().cancelDraggingSilently()

    def _entry_at(self, position: QPoint) -> Entry | None:
        item = self.itemAt(position)
        return item.data(_ROLE) if item else None

    def _is_on_close(self, position: QPoint) -> bool:
        if self.tabs.close_button == "never" or not self._entry_at(position):
            return False
        return self.close_rect(self.visualItemRect(self.itemAt(position))).contains(position)

    def mousePressEvent(self, event) -> None:
        entry = self._entry_at(event.position().toPoint())
        is_left = event.button() == Qt.MouseButton.LeftButton
        self._pressed = entry.id if entry and is_left else ""
        self._pressed_at = event.position().toPoint()

    def mouseMoveEvent(self, event) -> None:
        self.viewport().update()  # The close button under the pointer.
        if self._preview:
            self._drag()
            return
        if not (self._pressed and event.buttons() & Qt.MouseButton.LeftButton):
            return
        distance = (event.position().toPoint() - self._pressed_at).manhattanLength()
        if distance < QApplication.startDragDistance() or self._is_on_close(self._pressed_at):
            return
        self._dragged, self._pressed = self._pressed, ""
        self._preview = self._preview_of(self._dragged)
        keep_until_destroyed(self._preview)
        self._preview.draggingCanceled.connect(self._end_drag)  # With Esc.
        self._drag()

    def mouseReleaseEvent(self, event) -> None:
        position = event.position().toPoint()
        entry = self._entry_at(position)
        if event.button() == Qt.MouseButton.MiddleButton:
            if self.viewport().rect().contains(position):
                self.clicked_specially.emit(entry.id if entry else "", "middle")
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pressed, self._pressed = self._pressed, ""
        if self._preview:
            dragged, place = self._dragged, self._place
            preview = self._end_drag()
            if place:
                preview.cancelDraggingSilently()
                self.moved.emit(dragged, place.beside, place.index)
            else:
                preview.finishDragging()
                self.dropped.emit(dragged)
        elif entry and entry.id == pressed:
            if self._is_on_close(self._pressed_at):
                if self._is_on_close(position):
                    self.close_requested.emit(entry.id)
            else:
                self.chosen.emit(entry.id)

    def mouseDoubleClickEvent(self, event) -> None:
        position = event.position().toPoint()
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._is_on_close(position):  # Of the next pane, which has moved up.
            self.mousePressEvent(event)
            return
        entry = self._entry_at(position)
        self.clicked_specially.emit(entry.id if entry else "", "double")

    def contextMenuEvent(self, event) -> None:
        if (entry := self._entry_at(event.pos())) and not self._preview:
            self.menu_requested.emit(entry.id, event.globalPos())

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.viewport().update()

    def _drag(self) -> None:
        """Over the list, a line shows the place; elsewhere, the library shows its own."""
        position = self.viewport().mapFromGlobal(QCursor.pos())
        is_here = self.viewport().rect().contains(position)
        self._place = self._place_at(position.y()) if is_here else None
        self._preview.setVisible(self._place is None)
        self._preview.moveFloating()  # Over the list, this only hides the library's marks.
        self.viewport().update()

    def _end_drag(self) -> ads.CFloatingDragPreview | None:
        preview, self._preview = self._preview, None
        self._dragged, self._place = "", None
        self.viewport().update()
        return preview

    def _place_at(self, y: int) -> _Place | None:
        """The nearest one between two rows."""
        places = []
        row = 0
        for group in self._groups:
            for index, entry in enumerate(group):
                rect = self.visualItemRect(self.item(row))
                places.append(_Place(entry.id, index, rect.top()))
                if index == len(group) - 1:
                    places.append(_Place(entry.id, index + 1, rect.bottom()))
                row += 1
            row += 1  # The gap.
        return min(places, key=lambda place: abs(place.y - y), default=None)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._place:
            painter = QPainter(self.viewport())
            y = min(max(self._place.y - 1, 0), self.viewport().height() - 2)
            painter.fillRect(4, y, self.viewport().width() - 8, 2, QColor(self.colors.accent))


class _Delegate(QStyledItemDelegate):
    """Draws the rows like the tabs."""

    def __init__(self, view: TabList) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option, index) -> QSize:
        return index.data(Qt.ItemDataRole.SizeHintRole)

    def paint(self, painter: QPainter, option, index) -> None:
        colors, rect, view = self._view.colors, option.rect, self._view
        entry: Entry | None = index.data(_ROLE)
        if entry is None:
            line = QRect(rect.left() + 8, rect.center().y(), rect.width() - 16, 1)
            painter.fillRect(line, QColor(colors.border))
            return
        pointer = view.viewport().mapFromGlobal(QCursor.pos())
        is_hovered = view.viewport().underMouse() and rect.contains(pointer)
        hover = QColor(colors.text)
        hover.setAlphaF(0.09)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        tile = rect.adjusted(4, 1, -4, -1)
        if entry.is_shown or is_hovered:
            painter.setBrush(QColor(colors.terminal) if entry.is_shown else hover)
            painter.drawRoundedRect(tile, 5, 5)
        if entry.is_focused:
            painter.setBrush(QColor(colors.accent))
            painter.drawRoundedRect(QRect(tile.left(), tile.top() + 5, 3, tile.height() - 10), 1, 1)
        middle = rect.center().y() + 1
        icon = QRect(tile.left() + 10, middle - _ICON // 2, _ICON, _ICON)
        entry.icon.paint(painter, icon)
        right = tile.right() - 6
        mode = view.tabs.close_button
        if mode == "always" or mode == "hover" and is_hovered:
            button = view.close_rect(rect)
            if is_hovered and button.contains(pointer):
                painter.setBrush(hover)
                painter.drawRoundedRect(button, 4, 4)
            theme.icon("tab-close", colors).paint(painter, button.adjusted(3, 3, -3, -3))
            right = button.left() - 4
        text = QRect(icon.right() + 8, rect.top(), right - icon.right() - 8, rect.height())
        painter.setFont(view.font())
        painter.setPen(QColor(colors.text if entry.is_shown else colors.muted))
        title = painter.fontMetrics().elidedText(
            entry.title, Qt.TextElideMode.ElideRight, text.width()
        )
        flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.drawText(text, flags | Qt.TextFlag.TextSingleLine, title)
        painter.restore()
