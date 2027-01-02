"""The terminal screen: draws what a ghostty_vt.Terminal holds, and passes on keys, the
mouse and the input method. It works without a shell."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import (
    QDir,
    QEvent,
    QMimeData,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QGlyphRun,
    QGuiApplication,
    QImage,
    QInputMethodEvent,
    QPainter,
)
from PySide6.QtWidgets import QApplication, QWidget

from roomterm import ghostty_vt as vt
from roomterm import pasted_images, terminal_glyphs
from roomterm.appearance import COLOR_SCHEMES, MAX_FONT_SIZE, MIN_FONT_SIZE, Appearance
from roomterm.terminal_font import Face

# Around the text, in logical pixels. The scrollbar is in the right one.
_LEFT, _TOP, _RIGHT, _BOTTOM = 10, 8, 10, 6
_MIN_SLIDER = 24

# A pane that is not laid out yet has a tiny size; the shell would wrap its output to it.
MIN_COLS, MIN_ROWS = 10, 2

# Drawing takes at most a part of the time, so that the shell's output is never held up.
_FRAME_MS = 15
_DRAWING_SHARE = 1 / 4

_BLINK_MS = 600
_AUTOSCROLL_MS = 50
_WHEEL_STEP = 120  # Of QWheelEvent.angleDelta, for a notch.

# Some schemes have colors that are close to their background, and PowerShell uses those
# for what you type.
_MIN_CONTRAST = 3.0

_KEYS = {
    Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "numpad_enter",
    Qt.Key.Key_Backspace: "backspace", Qt.Key.Key_Tab: "tab", Qt.Key.Key_Backtab: "tab",
    Qt.Key.Key_Escape: "escape", Qt.Key.Key_Space: "space", Qt.Key.Key_Delete: "delete",
    Qt.Key.Key_Insert: "insert", Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end",
    Qt.Key.Key_PageUp: "page_up", Qt.Key.Key_PageDown: "page_down",
    Qt.Key.Key_Up: "arrow_up", Qt.Key.Key_Down: "arrow_down",
    Qt.Key.Key_Left: "arrow_left", Qt.Key.Key_Right: "arrow_right",
    Qt.Key.Key_Pause: "pause", Qt.Key.Key_Menu: "context_menu",
    Qt.Key.Key_Minus: "minus", Qt.Key.Key_Equal: "equal", Qt.Key.Key_Comma: "comma",
    Qt.Key.Key_Period: "period", Qt.Key.Key_Slash: "slash",
    Qt.Key.Key_Semicolon: "semicolon", Qt.Key.Key_Apostrophe: "quote",
    Qt.Key.Key_BracketLeft: "bracket_left", Qt.Key.Key_BracketRight: "bracket_right",
    Qt.Key.Key_Backslash: "backslash", Qt.Key.Key_QuoteLeft: "backquote",
}  # fmt: skip
_KEYS |= {Qt.Key(Qt.Key.Key_A + n): chr(ord("a") + n) for n in range(26)}
_KEYS |= {Qt.Key(Qt.Key.Key_0 + n): f"digit_{n}" for n in range(10)}
_KEYS |= {Qt.Key(Qt.Key.Key_F1 + n): f"f{n + 1}" for n in range(24)}
# With Ctrl, these stand for control characters. Which keys have them depends on the layout.
_CONTROL_SIGNS = Qt.Key.Key_At, Qt.Key.Key_AsciiCircum, Qt.Key.Key_Underscore

_BUTTONS = {
    Qt.MouseButton.LeftButton: vt.MOUSE_LEFT,
    Qt.MouseButton.MiddleButton: vt.MOUSE_MIDDLE,
}


@dataclass(frozen=True)
class Outline:
    """A line around the terminal. Towards its tab it is open, to go on around that."""

    color: str
    edge: str = "top"  # The one with the tab.
    tab: tuple[int, int] = (0, 0)  # From where to where it is there, if it is shown.


class TerminalView(QWidget):
    typed = Signal(str)  # What the shell is to get: typed, pasted or answered.
    resized = Signal(int, int)
    folder_told = Signal(str)

    def __init__(self, appearance: Appearance, is_preview: bool = False) -> None:
        super().__init__()
        self._is_preview = is_preview
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, not is_preview)
        # Not StrongFocus: when the pane in use is hidden, as by choosing another tab, Qt
        # would pass the keyboard on to any other pane first.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setMouseTracking(True)
        self.setAcceptDrops(not is_preview)

        self.terminal = vt.Terminal(80, 24, self.typed.emit, self.folder_told.emit)
        self._image: QImage | None = None  # The text, in the pixels of the screen.
        self._rows: list[vt.Row | None] = []
        self._drawn_at = self._drawing_ms = 0.0
        self._cursor = self.terminal.cursor
        self._cursor_is_on = True
        self._preedit = ""
        self._wheel = 0
        self._bar = (0, 0, 0)
        self._drag: str | None = None  # "text", "slider" or "program".
        self._drag_offset = 0
        self._is_block = False  # The selection being made.
        self._outline: Outline | None = None
        self._autoscroll_lines = 0
        self._pointer = QPointF()

        self._draw_timer = QTimer(self, singleShot=True)
        self._draw_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._draw_timer.timeout.connect(self._draw)
        self._blink_timer = QTimer(self, interval=_BLINK_MS)
        self._blink_timer.timeout.connect(self._blink)
        self._autoscroll_timer = QTimer(self, interval=_AUTOSCROLL_MS)
        self._autoscroll_timer.timeout.connect(self._autoscroll)
        self.destroyed.connect(self.terminal.close)

        self._appearance = appearance
        self.own_font_size = 0  # 0 for that from the settings.
        self._apply_appearance()

    # Appearance

    def set_appearance(self, appearance: Appearance) -> None:
        self._appearance = appearance
        self._apply_appearance()
        self._fit()
        self._draw_all()

    @property
    def font_size(self) -> int:
        return self.own_font_size or self._appearance.font_size

    def set_font_size(self, size: int) -> None:
        """Give this terminal its own, or with 0 that from the settings again."""
        own = 0 if size == self._appearance.font_size else size
        if own != self.own_font_size:
            self.own_font_size = own
            self._load_font()
            self._fit()
            self._draw_all()

    def change_font_size(self, step: int) -> None:
        self.set_font_size(min(max(self.font_size + step, MIN_FONT_SIZE), MAX_FONT_SIZE))

    def show_outline(self, outline: Outline | None) -> None:
        if outline != self._outline:
            self._outline = outline
            self.update()

    def _apply_appearance(self) -> None:
        appearance = self._appearance
        scheme = COLOR_SCHEMES[appearance.color_scheme]
        self.terminal.set_colors(scheme)
        self.terminal.set_cursor(appearance.cursor_style, appearance.cursor_blink)
        self._background = QColor(scheme["background"])
        self._selection = QColor(scheme["selection"])
        self._foreground = QColor(scheme["foreground"])
        self._load_font()
        # Qt uses ClearType only in images of the format of the screen.
        self._is_grayscale = appearance.antialiasing == "grayscale"
        formats = QImage.Format
        self._image_format = (
            formats.Format_RGBX8888 if self._is_grayscale else formats.Format_RGB32
        )

    def _load_font(self) -> None:
        self._ratio = self.devicePixelRatioF()
        families = self._appearance.font_families
        pixels = self.font_size * self.logicalDpiY() / 72 * self._ratio
        self._faces = [
            Face(families, pixels, bool(n & vt.BOLD), bool(n & vt.ITALIC)) for n in range(4)
        ]
        self._cell_width, self._cell_height, self._baseline = self._faces[0].cell()

    # Output

    def feed(self, text: str) -> None:
        self.terminal.write(text.encode("utf-8", "replace"))
        self._draw_soon()

    def read_rows(self) -> list[vt.Row]:
        """The rows of the program's screen now, also while the view is hidden or shows
        earlier lines."""
        total, first, shown = self.terminal.scrollbar()
        self.terminal.scroll_to_bottom()
        _, rows = self.terminal.read_frame(all_rows=True)
        if first + shown < total:
            self.terminal.scroll_to(first)
        self._draw_all()  # The terminal takes them for drawn.
        return [rows[y] for y in sorted(rows)]

    def _draw_soon(self) -> None:
        if self._draw_timer.isActive() or not self.isVisible():
            return
        pause = max(_FRAME_MS, self._drawing_ms / _DRAWING_SHARE)
        since = (time.perf_counter() - self._drawn_at) * 1000
        self._draw_timer.start(max(0, round(pause - since)))

    # Size

    def grid_size(self) -> tuple[int, int]:
        """The columns and rows that fit, or those so far if the size is not real yet."""
        width = (self.width() - _LEFT - _RIGHT) * self._ratio
        height = (self.height() - _TOP - _BOTTOM) * self._ratio
        cols, rows = int(width // self._cell_width), int(height // self._cell_height)
        if cols < MIN_COLS or rows < MIN_ROWS:
            return self.terminal.cols, self.terminal.rows
        return cols, rows

    def _fit(self) -> None:
        if self.devicePixelRatioF() != self._ratio:
            self._load_font()
        size = self.grid_size()
        if size != (self.terminal.cols, self.terminal.rows):
            self.terminal.resize(*size, self._cell_width, self._cell_height)
            self.resized.emit(*size)

    def sizeHint(self) -> QSize:
        return QSize(800, 600)  # Without one, new panes would be tiny.

    def resizeEvent(self, _event) -> None:
        self._fit()
        self._draw_all()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit()
        self._draw_all()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._image = None  # Takes some megabytes; drawn again when shown.

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self._fit()
            self._draw_all()
        return super().event(event)

    # Drawing. The text is drawn into an image when it changes; paintEvent only copies it
    # and adds the cursor and the like.

    def _draw_all(self) -> None:
        self._image = None
        if self.isVisible():
            self._draw()

    def _draw(self) -> None:
        if not self.isVisible():
            return
        started = time.perf_counter()
        terminal = self.terminal
        width, height = terminal.cols * self._cell_width, terminal.rows * self._cell_height
        is_new = self._image is None or self._image.size().toTuple() != (width, height)
        if is_new:
            self._image = QImage(width, height, self._image_format)
            self._image.fill(self._background)
            self._rows = [None] * terminal.rows
        moved, rows = terminal.read_frame(all_rows=is_new)
        if len(self._rows) == terminal.rows:
            if moved and not is_new and len(rows) == terminal.rows:
                self._move_rows(moved)
            painter = QPainter(self._image)
            changed = [y for y, row in rows.items() if row != self._rows[y]]
            for y in changed:
                self._rows[y] = rows[y]
                self._draw_row(painter, y, rows[y])
            painter.end()
            if is_new or moved:
                self.update()
            elif changed:
                self._update_rows(changed[0], changed[-1])
        self._show_cursor()
        if (bar := terminal.scrollbar()) != self._bar:
            self._bar = bar
            self.update()
        if rows:  # If nothing has changed, the answer to a key need not wait.
            self._drawn_at = time.perf_counter()
            self._drawing_ms = (self._drawn_at - started) * 1000
        if terminal.is_held:  # In case the program never ends its frame.
            QTimer.singleShot(1100, self, self._draw_soon)

    def _move_rows(self, count: int) -> None:
        """Move what is drawn up by `count` rows, or down."""
        kept = len(self._rows) - abs(count)
        size = self._image.bytesPerLine() * self._cell_height
        pixels = self._image.bits()
        above, below = max(0, -count), max(0, count)
        pixels[above * size : (above + kept) * size] = (
            pixels[below * size : (below + kept) * size]
        )  # fmt: skip
        self._rows[above : above + kept] = self._rows[below : below + kept]
        # The others are new, and are drawn even if they look like those before.
        for y in range(kept, len(self._rows)) if count > 0 else range(above):
            self._rows[y] = None

    def _update_rows(self, first: int, last: int) -> None:
        top = first * self._cell_height / self._ratio + _TOP
        bottom = (last + 1) * self._cell_height / self._ratio + _TOP
        self.update(0, int(top), self.width(), int(bottom - top) + 2)

    def _draw_row(self, painter: QPainter, y: int, row: vt.Row) -> None:
        width, height, top = self._cell_width, self._cell_height, y * self._cell_height
        # Letters of other fonts can be higher than the row.
        painter.setClipRect(0, top, self._image.width(), height)
        painter.fillRect(0, top, self._image.width(), height, self._background)
        background = self.terminal.background
        for run in row.runs:
            if run.bg != background:
                painter.fillRect(
                    run.start * width, top, (run.end - run.start) * width, height,
                    _color(run.bg),
                )  # fmt: skip
        runs = [run for run in row.runs if run.text or run.others or run.flags]
        for run in runs:
            self._draw_run(painter, top, run)
        if row.selected:
            start, end = row.selected
            selected = QRect(start * width, top, (end - start + 1) * width, height)
            painter.setClipRect(selected)
            painter.fillRect(selected, self._selection)
            behind = self._selection.rgb() & 0xFFFFFF
            for run in runs:
                self._draw_run(painter, top, run._replace(bg=behind))

    def _draw_run(self, painter: QPainter, top: int, run: vt.Run) -> None:
        width, height = self._cell_width, self._cell_height
        color = _color(_readable(run.fg, run.bg))
        face = self._faces[run.flags & (vt.BOLD | vt.ITALIC)]
        baseline = top + self._baseline
        if run.text:
            start = QPointF(run.start * width, baseline)
            self._draw_glyphs(painter, start, color, face.ascii(run.text, width))
        for column, text, cells in run.others:
            left = column * width
            code = ord(text[0])
            if code in terminal_glyphs.DRAWN:
                exact = _color(run.fg)
                terminal_glyphs.draw(painter, code, left, top, width, height, exact)
                continue
            shape = face.shape(text, width if cells == 1 else 0)
            # Whole pixels, for sharp lines.
            start = QPointF(left + round((cells * width - shape.width) / 2), baseline)
            self._draw_glyphs(painter, start, color, *shape.runs)
        if not run.flags & ~(vt.BOLD | vt.ITALIC):
            return
        left, length = run.start * width, (run.end - run.start) * width
        line = max(1, round(self._ratio))
        if run.flags & vt.UNDERLINE:
            painter.fillRect(left, baseline + 2 * line, length, line, color)
            if run.flags & vt.UNDERLINE == 2 << 8:
                painter.fillRect(left, baseline + 4 * line, length, line, color)
        if run.flags & vt.STRIKEOUT:
            painter.fillRect(left, top + height * 11 // 20, length, line, color)
        if run.flags & vt.OVERLINE:
            painter.fillRect(left, top, length, line, color)

    def _draw_glyphs(
        self, painter: QPainter, start: QPointF, color: QColor, *glyphs: QGlyphRun
    ) -> None:
        for pen in (color, _boost(color.rgb())) if self._is_grayscale else (color,):
            painter.setPen(pen)
            for run in glyphs:
                painter.drawGlyphRun(start, run)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(event.rect(), self._background)
        if self._image is None:
            return
        painter.save()
        painter.scale(1 / self._ratio, 1 / self._ratio)
        painter.translate(round(_LEFT * self._ratio), round(_TOP * self._ratio))
        painter.drawImage(0, 0, self._image)
        self._paint_hint(painter)
        if self._preedit:
            self._paint_preedit(painter)
        else:
            self._paint_cursor(painter)
        painter.restore()
        self._paint_scrollbar(painter)
        if self._outline:
            self._paint_outline(painter, self._outline)

    def _paint_outline(self, painter: QPainter, outline: Outline) -> None:
        """In the margins, so that it takes no room from the text."""
        line = max(1, round(self._ratio)) / self._ratio  # Whole pixels.
        width, height = self.width(), self.height()
        start, end = outline.tab
        across = [(0, width)]
        if start < end:  # The lines at the sides of the tab end in the corners.
            across = [(0, start + line), (end - line, width)]
        top, bottom = 0, height - line
        tab_side, other = (bottom, top) if outline.edge == "bottom" else (top, bottom)
        color = QColor(outline.color)
        for left, right in across:
            painter.fillRect(QRectF(left, tab_side, right - left, line), color)
        painter.fillRect(QRectF(0, other, width, line), color)
        for x in (0, width - line):
            painter.fillRect(QRectF(x, 0, line, height), color)

    def _paint_hint(self, painter: QPainter) -> None:
        """For what a pane shows that is not from the program."""

    def _paint_run(self, painter: QPainter, y: int, run: vt.Run) -> None:
        """Put a run over the row. Its letters look like the others, which takes an image
        in the same format."""
        x, top, width = run.start * self._cell_width, y * self._cell_height, run.end - run.start
        image = QImage(width * self._cell_width, self._cell_height, self._image_format)
        image.fill(_color(run.bg))
        on_image = QPainter(image)
        on_image.translate(-x, -top)
        self._draw_run(on_image, top, run)
        on_image.end()
        painter.drawImage(x, top, image)

    def _paint_cell(self, painter: QPainter, x: int, y: int, fg: int, bg: int) -> None:
        """Put the character of the cell over it in other colors."""
        run, text, cells = self._cell_at(x, y)
        others = () if text.isascii() else ((x, text, cells),)
        text, flags = text if text.isascii() else "", run.flags & (vt.BOLD | vt.ITALIC)
        self._paint_run(painter, y, vt.Run(x, x + cells, fg, bg, flags, text, others))

    def _paint_cursor(self, painter: QPainter) -> None:
        cursor = self._cursor
        if not cursor.is_shown or cursor.y >= len(self._rows):
            return
        is_active = self.hasFocus() or self._is_preview
        if is_active and not self._cursor_is_on:
            return
        x, y = cursor.x * self._cell_width, cursor.y * self._cell_height
        _, text, cells = self._cell_at(cursor.x, cursor.y)
        width, height = cells * self._cell_width, self._cell_height
        color = _color(self.terminal.cursor_color)
        line = max(1, round(self._ratio))
        style = cursor.style if is_active else "hollow"
        if style == "bar":
            painter.fillRect(x, y, line, height, color)
        elif style == "underline":
            painter.fillRect(x, y + height - line, width, line, color)
        elif style == "hollow":
            painter.setPen(color)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(x, y, width - 1, height - 1)
        else:
            painter.fillRect(x, y, width, height, color)
            if text.strip():
                fg, bg = self.terminal.background, self.terminal.cursor_color
                self._paint_cell(painter, cursor.x, cursor.y, fg, bg)

    def _cell_at(self, x: int, y: int) -> tuple[vt.Run | None, str, int]:
        """The run with the cell, and the text and width of the cell."""
        row = self._rows[y]
        for run in row.runs if row else ():
            if run.start <= x < run.end:
                for column, text, cells in run.others:
                    if column == x:
                        return run, text, cells
                return run, run.text[x - run.start :][:1], 1
        return None, "", 1

    def _paint_preedit(self, painter: QPainter) -> None:
        """What is being composed with an input method, over the text."""
        shape = self._faces[0].shape(self._preedit)
        width, height = max(1, round(shape.width)), self._cell_height
        composed = QImage(width, height, self._image_format)
        composed.fill(self._selection)
        on_composed = QPainter(composed)
        start = QPointF(0, self._baseline)
        self._draw_glyphs(on_composed, start, self._foreground, *shape.runs)
        line = max(1, round(self._ratio))
        on_composed.fillRect(0, height - line, width, line, self._foreground)
        on_composed.end()
        x = min(self._cursor.x * self._cell_width, self._image.width() - width)
        painter.drawImage(max(0, x), self._cursor.y * height, composed)

    # Cursor

    def _show_cursor(self) -> None:
        """Paint the cursor where it is now, and off where it was."""
        cursor, before = self.terminal.cursor, self._cursor
        if cursor != before:
            self._cursor = cursor
            self._cursor_is_on = True
            self._update_rows(before.y, before.y)
            self._update_rows(cursor.y, cursor.y)
            if self.hasFocus():
                self.updateMicroFocus()
        blinks = cursor.is_blinking and cursor.is_shown
        blinks = blinks and (self.hasFocus() or self._is_preview) and self.isVisible()
        if not blinks:
            self._blink_timer.stop()
            self._cursor_is_on = True
        elif cursor != before or not self._blink_timer.isActive():
            self._blink_timer.start()

    def _blink(self) -> None:
        self._cursor_is_on = not self._cursor_is_on
        self._update_rows(self._cursor.y, self._cursor.y)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._change_focus("\x1b[I")

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._change_focus("\x1b[O")

    def _change_focus(self, report: str) -> None:
        if self.terminal.tracks_focus:
            self.typed.emit(report)
        self._show_cursor()
        self._update_rows(self._cursor.y, self._cursor.y)

    # Keys

    def focusNextPrevChild(self, _is_next: bool) -> bool:
        return False  # The Tab key is for the shell.

    # Copy and paste keys changed here also go into _COPY_AND_PASTE in shortcuts.py.
    def keyPressEvent(self, event) -> None:
        held = event.modifiers()
        shift = bool(held & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(held & Qt.KeyboardModifier.ControlModifier)
        alt = bool(held & Qt.KeyboardModifier.AltModifier)
        key = event.key()
        if ctrl and ord("A") <= event.nativeVirtualKey() <= ord("Z"):
            key = event.nativeVirtualKey()  # Also where the layout has Cyrillic letters, say.
        if ctrl and not alt and key == Qt.Key.Key_C and (shift or self.selected_text()):
            self.copy_selection()
            return
        if (ctrl and not alt and key == Qt.Key.Key_V) or (
            shift and not ctrl and key == Qt.Key.Key_Insert
        ):
            self.paste()
            return
        if ctrl and not alt and key in _CONTROL_SIGNS:
            self._type(chr(key & 0x1F))
            return
        text = event.text()
        if not text.isprintable() or (ctrl and not alt):
            text = ""
        if text and ctrl == alt:  # Ctrl and Alt together are AltGr.
            self._type(text)
            return
        name = _KEYS.get(key)
        if name is None and not text:
            event.ignore()
            return
        self._type(
            self.terminal.encode_key(
                vt.KEYS[name or "unidentified"],
                shift * vt.SHIFT | ctrl * vt.CTRL | alt * vt.ALT,
                text,
                chr(key).lower() if 32 < key < 127 else "",
                (event.nativeVirtualKey(), event.nativeScanCode()),
            )
        )

    def _type(self, text: str) -> None:
        if not text:
            return
        self.terminal.clear_selection()
        self.terminal.scroll_to_bottom()
        self._cursor_is_on = True
        self.typed.emit(text)
        self._draw_soon()

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        self._preedit = event.preeditString()
        if event.commitString():
            self._type(event.commitString())
        self.update()

    def inputMethodQuery(self, query):
        if query == Qt.InputMethodQuery.ImEnabled:
            return not self._is_preview
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            return QRect(
                int(self._cursor.x * self._cell_width / self._ratio) + _LEFT,
                int(self._cursor.y * self._cell_height / self._ratio) + _TOP,
                1,
                int(self._cell_height / self._ratio),
            )
        if query == Qt.InputMethodQuery.ImFont:
            return QFont(self._appearance.font_families, self.font_size)
        return super().inputMethodQuery(query)

    # Copy and paste

    def selected_text(self) -> str:
        return self.terminal.selected_text()

    def copy_selection(self) -> None:
        if text := self.selected_text():
            QGuiApplication.clipboard().setText(text)
            self.terminal.clear_selection()
            self._draw_soon()

    def paste(self) -> None:
        self._insert(QGuiApplication.clipboard().mimeData())

    def _insert(self, data: QMimeData) -> None:
        if text := _pasted_text(data):
            self._type(self.terminal.encode_paste(text))

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasText() or event.mimeData().hasImage():  # Files are text too.
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event) -> None:
        event.setDropAction(Qt.DropAction.CopyAction)  # Never moves the files.
        event.accept()
        self.window().activateWindow()
        self.setFocus()
        self._insert(event.mimeData())

    def contextMenuEvent(self, event) -> None:
        if event.reason() == event.Reason.Keyboard:
            return  # The key has gone to the shell.
        if self.selected_text():
            self.copy_selection()
        else:
            self.paste()

    # Mouse

    def _cell_under(self, position: QPointF) -> tuple[int, int, float, float]:
        """The nearest cell, and the position in pixels of the text."""
        x = (position.x() - _LEFT) * self._ratio
        y = (position.y() - _TOP) * self._ratio
        col = min(max(0, int(x // self._cell_width)), self.terminal.cols - 1)
        row = min(max(0, int(y // self._cell_height)), self.terminal.rows - 1)
        return col, row, x, y

    def _report_mouse(self, action: int, button: int, event) -> None:
        held, terminal = event.modifiers(), self.terminal
        _, _, x, y = self._cell_under(event.position())
        report = terminal.encode_mouse(
            action, button,
            bool(held & Qt.KeyboardModifier.ShiftModifier) * vt.SHIFT
            | bool(held & Qt.KeyboardModifier.ControlModifier) * vt.CTRL
            | bool(held & Qt.KeyboardModifier.AltModifier) * vt.ALT,
            x, y,
            (terminal.cols * self._cell_width, terminal.rows * self._cell_height,
             self._cell_width, self._cell_height),
        )  # fmt: skip
        if report:
            self.typed.emit(report)

    def _is_for_program(self, event) -> bool:
        """Holding Shift selects text even if the program wants the mouse."""
        is_shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        return self.terminal.tracks_mouse and not is_shift

    def mousePressEvent(self, event) -> None:
        button = _BUTTONS.get(event.button())
        is_left = event.button() == Qt.MouseButton.LeftButton
        if is_left and (slider := self._slider()) and event.position().x() >= slider.left():
            self._drag = "slider"
            y = round(event.position().y())
            is_on = slider.top() <= y <= slider.bottom()
            self._drag_offset = y - slider.top() if is_on else slider.height() // 2
            self._move_slider(y)
        elif button and self._is_for_program(event):
            self._drag = "program"
            self._report_mouse(vt.MOUSE_PRESS, button, event)
        elif is_left:
            self._drag = "text"
            hints = QGuiApplication.styleHints()
            self.terminal.start_selection(
                *self._cell_under(event.position()),
                hints.mouseDoubleClickInterval(), hints.startDragDistance(),
            )  # fmt: skip
            self._draw_soon()

    def mouseDoubleClickEvent(self, event) -> None:
        self.mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._pointer = event.position()
        if self._drag == "slider":
            self._move_slider(round(event.position().y()))
        elif self._drag == "text":
            self._is_block = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            self._extend_selection()
        elif self._is_for_program(event):
            button = next((_BUTTONS[b] for b in _BUTTONS if event.buttons() & b), 0)
            self._report_mouse(vt.MOUSE_MOVE, button, event)
        slider = self._slider()
        is_on_bar = slider and event.position().x() >= slider.left()
        is_arrow = self._drag == "slider" or is_on_bar or self._is_for_program(event)
        shape = Qt.CursorShape.ArrowCursor if is_arrow else Qt.CursorShape.IBeamCursor
        if self.cursor().shape() != shape:
            self.setCursor(shape)

    def mouseReleaseEvent(self, event) -> None:
        drag, self._drag = self._drag, None
        self._autoscroll_timer.stop()
        if drag == "program" and (button := _BUTTONS.get(event.button())):
            self._report_mouse(vt.MOUSE_RELEASE, button, event)
        elif drag == "text":
            self.terminal.end_selection(*self._cell_under(event.position())[:2])
        self.update()

    def _extend_selection(self) -> None:
        self._autoscroll_lines = self.terminal.extend_selection(
            *self._cell_under(self._pointer), self._cell_width,
            self.terminal.rows * self._cell_height, self._is_block,
        )  # fmt: skip
        if not self._autoscroll_lines:
            self._autoscroll_timer.stop()
        elif not self._autoscroll_timer.isActive():
            self._autoscroll_timer.start()
        self._draw_soon()

    def _autoscroll(self) -> None:
        self.terminal.scroll(self._autoscroll_lines)
        self._extend_selection()

    def wheelEvent(self, event) -> None:
        self._wheel += event.angleDelta().y()
        notches = int(self._wheel / _WHEEL_STEP)
        if self._is_for_program(event):
            self._wheel -= notches * _WHEEL_STEP
            button = vt.WHEEL_UP if notches > 0 else vt.WHEEL_DOWN
            for _ in range(abs(notches)):
                self._report_mouse(vt.MOUSE_PRESS, button, event)
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._wheel -= notches * _WHEEL_STEP
            self.change_font_size(notches)
            return
        # Touchpads send parts of a notch, which are still whole lines.
        step = _WHEEL_STEP / max(1, QApplication.wheelScrollLines())
        lines = int(self._wheel / step)
        self._wheel -= round(lines * step)
        if self.terminal.is_alternate_screen:  # It has no scrollback.
            key = vt.KEYS["arrow_up" if lines > 0 else "arrow_down"]
            self.typed.emit(self.terminal.encode_key(key, 0) * abs(lines))
        elif lines:
            self.terminal.scroll(-lines)
            self._draw_soon()

    # Scrollbar

    def _slider(self) -> QRect | None:
        """Where the slider is, if there is anything to scroll."""
        total, offset, shown = self._bar
        if self._is_preview or total <= shown:
            return None
        length = max(_MIN_SLIDER, self.height() * shown // total)
        top = (self.height() - length) * offset // (total - shown)
        return QRect(self.width() - _RIGHT, top, _RIGHT, length)

    def _move_slider(self, y: int) -> None:
        if not (slider := self._slider()):
            return  # The scrollback was cleared, or a program has the screen now.
        total, _, shown = self._bar
        space = self.height() - slider.height()
        if space > 0:
            part = min(max(0, (y - self._drag_offset) / space), 1)
            self.terminal.scroll_to(round(part * (total - shown)))
        self._draw_soon()

    def _paint_scrollbar(self, painter: QPainter) -> None:
        slider = self._slider()
        if not slider:
            return
        total, offset, shown = self._bar
        is_dragged = self._drag == "slider"
        if not (is_dragged or self.underMouse() or offset + shown < total):
            return
        color = QColor(self._foreground)
        color.setAlpha(0x59 if is_dragged else 0x33)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(slider.adjusted(2, 1, -2, -1), 3, 3)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()


def _pasted_text(data: QMimeData) -> str:
    """The text, or the paths of copied files. Qt would make URLs of those, but Claude
    Code recognizes an image, such as a new screenshot, by its path. One without a file is
    saved for that."""
    if data.hasImage() and not data.hasText():
        saved = pasted_images.save(QImage(data.imageData()))
        paths = [str(saved)] if saved else []
    elif data.hasFormat("text/plain") or not data.hasUrls():
        return data.text()
    else:
        paths = [QDir.toNativeSeparators(url.toLocalFile()) for url in data.urls()]
    if not all(paths):
        return data.text()
    # Quoted if a shell could take it for more than one word.
    return " ".join(
        path if re.fullmatch(r"[\w.:~\\-]+", path) else f'"{path}"' for path in paths
    )


@lru_cache(maxsize=4096)
def _color(number: int) -> QColor:
    return QColor(number)


@lru_cache(maxsize=4096)
def _boost(number: int) -> QColor:
    """What to draw grayscale text with once more. The lighter its color, the thinner it
    is than that of Windows Terminal; the factor is measured."""
    color = QColor(number)
    color.setAlphaF(0.8 * ((color.redF() + color.greenF() + color.blueF()) / 3) ** 0.5)
    return color


@lru_cache(maxsize=4096)
def _readable(fg: int, bg: int) -> int:
    """`fg`, made lighter or darker if it is too close to `bg`."""
    if fg == bg or _contrast(fg, bg) >= _MIN_CONTRAST:
        return fg  # The same color is meant to hide the text.
    towards = [0xFFFFFF, 0] if _luminance(bg) < 0.18 else [0, 0xFFFFFF]
    for end in towards:
        for step in range(1, 11):
            mixed = sum(
                round((fg >> bit & 255) + ((end >> bit & 255) - (fg >> bit & 255)) * step / 10)
                << bit
                for bit in (0, 8, 16)
            )
            if _contrast(mixed, bg) >= _MIN_CONTRAST:
                return mixed
    return fg


def _contrast(a: int, b: int) -> float:
    light, dark = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _luminance(color: int) -> float:
    def linear(part: int) -> float:
        value = part / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(color >> bit & 255) for bit in (16, 8, 0))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue
