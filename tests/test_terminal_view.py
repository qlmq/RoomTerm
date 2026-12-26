"""The terminal screen without a shell: what it draws, and what it does with input."""

import os
import time

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QInputMethodEvent,
    QKeyEvent,
    QMouseEvent,
    QWheelEvent,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from roomterm import paths
from roomterm.appearance import Appearance
from roomterm.terminal_font import Face
from roomterm.terminal_view import TerminalView, _contrast, _pasted_text, _readable
from roomterm.terminal_widget import TerminalPreview
from qt_wait import pause, wait_until

LEFT = Qt.MouseButton.LeftButton
SHIFT, ALT = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier
CTRL = Qt.KeyboardModifier.ControlModifier
NONE = Qt.KeyboardModifier.NoModifier
BACKGROUND = "#0c0c0c"


@pytest.fixture
def view():
    view = TerminalView(Appearance(cursor_blink=False))
    view.typed_texts = []
    view.typed.connect(view.typed_texts.append)
    view.resize(700, 400)
    view.show()
    view.activateWindow()
    view.setFocus()
    assert wait_until(view.hasFocus)
    yield view
    view.close()
    view.deleteLater()


def cell(view, column, row, part=0.5):
    """The middle of a cell, or further to the right."""
    ratio = view.devicePixelRatioF()
    x = 10 + (column + part) * view._cell_width / ratio
    y = 8 + (row + 0.5) * view._cell_height / ratio
    return QPoint(int(x), int(y))


def colors(view, column, row, cells=1):
    """The colors in cells, as they are on the screen."""
    ratio = view.devicePixelRatioF()
    image = view.grab().toImage()
    left = round(10 * ratio) + column * view._cell_width
    top = round(8 * ratio) + row * view._cell_height
    return {
        image.pixelColor(x, y).name()
        for x in range(left, left + cells * view._cell_width)
        for y in range(top, top + view._cell_height)
    }


def show(view, text):
    view.feed(text)
    pause(80)


def drag(view, start, end, modifiers=NONE):
    """From the cell at `start` to that at `end`, which is selected as well."""
    # A cell counts from a bit after its middle.
    start, end = cell(view, *start), cell(view, *end, 0.9)
    QTest.mousePress(view, LEFT, modifiers, start)
    # QTest.mouseMove has no buttons or modifiers.
    for point in ((start + end) / 2, end):
        move(view, point, LEFT, modifiers)
    QTest.mouseRelease(view, LEFT, modifiers, end)
    pause(50)


def move(view, point, buttons, modifiers=NONE):
    kind = QEvent.Type.MouseMove
    at, on_screen = QPointF(point), QPointF(view.mapToGlobal(point))
    event = QMouseEvent(kind, at, on_screen, Qt.MouseButton.NoButton, buttons, modifiers)
    QApplication.sendEvent(view, event)


def turn_wheel(view, notches, point=None, modifiers=NONE):
    point = point or cell(view, 5, 5)
    event = QWheelEvent(
        QPointF(point), QPointF(view.mapToGlobal(point)), QPoint(),
        QPoint(0, round(120 * notches)), Qt.MouseButton.NoButton, modifiers,
        Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    QApplication.sendEvent(view, event)
    pause(50)


def right_click(view):
    point = cell(view, 5, 5)
    reason = QContextMenuEvent.Reason.Mouse
    QApplication.sendEvent(view, QContextMenuEvent(reason, point, view.mapToGlobal(point)))
    pause(50)


def test_text_and_colors_are_drawn(view):
    show(view, "\x1b[?25l\x1b[41m \x1b[0m \x1b[38;2;1;250;3m█\x1b[0m日 \x1b[7m \x1b[0m")
    assert colors(view, 0, 0) == {"#c50f1f"}
    assert colors(view, 1, 0) == {BACKGROUND}
    assert colors(view, 2, 0) == {"#01fa03"}  # Without gaps.
    assert len(colors(view, 3, 0)) > 1 and len(colors(view, 4, 0)) > 1
    assert colors(view, 6, 0) == {"#cccccc"}
    show(view, "\x1b[H\x1b[K")
    assert colors(view, 0, 0, 7) == {BACKGROUND}


def has_colored_edges(view):
    """Whether gray text has colors, as ClearType gives it."""
    image = view.grab().toImage()
    found = (image.pixelColor(x, y) for x in range(200) for y in range(60))
    return any(abs(color.red() - color.blue()) > 8 for color in found)


def test_antialiasing(view):
    show(view, "gray text\b")  # With the cursor on the last letter.
    assert not has_colored_edges(view)
    QApplication.sendEvent(view, QInputMethodEvent("にほんabc", []))
    assert not has_colored_edges(view)
    QApplication.sendEvent(view, QInputMethodEvent("", []))
    view.set_appearance(Appearance(cursor_blink=False, antialiasing="cleartype"))
    is_on = QSettings(r"HKEY_CURRENT_USER\Control Panel\Desktop", QSettings.NativeFormat)
    if is_on.value("FontSmoothing") == "2" and is_on.value("FontSmoothingType") == 2:
        assert has_colored_edges(view)


def test_the_size_of_the_font_is_not_rounded():
    # A letter is half as wide as the font is high.
    assert Face(["MS Gothic"], 44 / 3, False, False).cell()[:2] == (7, 15)
    assert Face(["MS Gothic"], 15, False, False).cell()[:2] == (8, 15)
    width = Face(["MS Gothic"], 44 / 3, False, False).shape("日").width
    assert width == pytest.approx(44 / 3, abs=0.1)


@pytest.mark.parametrize("font", ["Cascadia Mono", "MS Gothic"])
def test_symbols_fit_into_their_cells(view, font):
    view.set_appearance(Appearance(cursor_blink=False, font_family=font))
    symbols = "●⏺⏸ℹ⚠☐☒✻✔★⎿⬆⌘"
    view.feed("\x1b[?25l" + "\r\n".join(f" {symbol}" for symbol in symbols))
    view._draw_all()
    assert not has_colored_edges(view)  # As emoji they would be.
    image, width, height = view._image, view._cell_width, view._cell_height
    for row, symbol in enumerate(symbols):
        drawn = [
            x for x in range(4 * width) for y in range(row * height, (row + 1) * height)
            if image.pixelColor(x, y).lightness() > 80  # Not the faint edges of a line.
        ]  # fmt: skip
        assert drawn and width - 1 <= min(drawn) and max(drawn) <= 2 * width, symbol
    # Nothing else is changed: real emoji, and what fits already.
    view.feed("\x1b[H\x1b[2J🚀")
    view._draw_all()
    assert has_colored_edges(view)
    face, width = view._faces[0], view._cell_width
    assert face.shape("é", width).width == face.shape("é").width


def test_scrolled_text_looks_as_if_drawn_anew(view):
    show(view, "".join(f"\r\n\x1b[3{n % 8}m{n} 日本 │━╋╬╗" for n in range(60)))
    for lines in (3, -10, 4, -200, 500):
        view.terminal.scroll(lines)
        view._draw_soon()
        pause(60)
        moved = view._image.copy()
        view._draw_all()
        assert moved == view._image, lines
    show(view, "\x1b[2;8r\x1b[8;1H\nin a region\x1b[r")
    moved = view._image.copy()
    view._draw_all()
    assert moved == view._image


def test_boxes_are_joined(view):
    show(view, "\x1b[?25l┌┬┐\r\n├┼┤\r\n└┴┘")
    ratio = view.devicePixelRatioF()
    image = view.grab().toImage()
    width, height = view._cell_width, view._cell_height
    left, top = round(10 * ratio), round(8 * ratio)
    middle = (width - max(1, round(width / 8))) // 2
    for y in range(top + height // 2, top + 2 * height + height // 2):
        assert image.pixelColor(left + width + middle, y).name() == "#cccccc", y


def test_cursor(view):
    cursor = "#ffffff"
    show(view, " ")
    assert colors(view, 1, 0) == {cursor}  # A block.
    show(view, "\x1b[5 q")
    assert colors(view, 1, 0) == {cursor, BACKGROUND}
    show(view, "\x1b[2 q")
    view.clearFocus()
    pause(50)
    assert colors(view, 1, 0) == {cursor, BACKGROUND}  # Its outline.
    show(view, "\x1b[?25l")
    assert colors(view, 1, 0) == {BACKGROUND}


def test_preview_has_the_cursor_without_the_focus():
    preview = TerminalPreview(Appearance(cursor_blink=False), "ab")
    preview.resize(300, 100)
    preview.show()
    pause(100)
    assert colors(preview, 2, 0) == {"#ffffff"}
    preview.close()
    preview.deleteLater()


def test_unreadable_colors_are_changed():
    assert _readable(0xCCCCCC, 0x0C0C0C) == 0xCCCCCC
    for fg, bg in ((0x0037DA, 0x0C0C0C), (0xEEEEEE, 0xFFFFFF), (0x777777, 0x808080)):
        assert _contrast(_readable(fg, bg), bg) >= 3
    assert _readable(0x123456, 0x123456) == 0x123456  # Hidden on purpose.


def test_text_stays_visible_while_resizing(view):
    show(view, "some text\r\n" * 5)
    sizes = []
    view.resized.connect(lambda *size: sizes.append(size))
    for step in range(1, 20):
        view.resize(700 + 15 * step, 400)
        QApplication.processEvents()
        assert len(colors(view, 0, 0, 4)) > 1
    assert len(sizes) > 5
    assert sizes[-1] == view.grid_size() == (view.terminal.cols, view.terminal.rows)


def test_a_tiny_size_is_not_used(view):
    before = view.terminal.cols, view.terminal.rows
    view.resize(60, 20)
    pause(50)
    assert (view.terminal.cols, view.terminal.rows) == before


def test_a_hidden_terminal_keeps_up(view):
    view.hide()
    assert view._image is None
    view.feed("█")
    pause(50)
    assert view._image is None
    view.show()
    pause(50)
    assert colors(view, 0, 0) == {"#cccccc"}


def test_selecting_and_copying(view, clipboard):
    show(view, "first line\r\nsecond wörd-x 日本語\r\nthird")
    drag(view, (6, 0), (5, 1))
    assert view.selected_text() == "line\nsecond"
    assert len(colors(view, 1, 1) - colors(view, 8, 1)) > 0
    QTest.keyClick(view, Qt.Key.Key_C, CTRL)
    assert clipboard.text() == "line\nsecond"
    assert view.selected_text() == "" and view.typed_texts == []
    QTest.keyClick(view, Qt.Key.Key_C, CTRL)
    assert view.typed_texts == ["\x03"]  # Nothing is selected now.

    drag(view, (0, 0), (3, 2), ALT)
    assert view.selected_text() == "firs\nseco\nthir"
    QTest.mouseClick(view, LEFT, pos=cell(view, 8, 3))
    assert view.selected_text() == ""


def test_double_click_selects_the_word_and_a_third_the_line(view):
    show(view, "some words here")
    point = cell(view, 7, 0)
    QTest.mouseClick(view, LEFT, pos=point)
    QTest.mouseDClick(view, LEFT, pos=point)
    assert view.selected_text() == "words"
    QTest.mouseClick(view, LEFT, pos=point)
    assert view.selected_text() == "some words here"


def test_dragging_out_of_the_window_scrolls(view):
    show(view, "".join(f"line {n}\r\n" for n in range(100)))
    before = view.terminal.scrollbar()[1]
    QTest.mousePress(view, LEFT, pos=cell(view, 0, 5))
    move(view, QPoint(50, -30), LEFT)
    assert wait_until(lambda: view.terminal.scrollbar()[1] < before - 3, 3)
    QTest.mouseRelease(view, LEFT, pos=QPoint(50, -30))
    at = view.terminal.scrollbar()[1]
    pause(150)
    assert view.terminal.scrollbar()[1] == at
    assert len(view.selected_text().splitlines()) > 8

    above = QPoint(cell(view, 3, 0, 0.9).x(), -30)
    QTest.mousePress(view, LEFT, pos=cell(view, 0, 9))
    move(view, above, LEFT, ALT)
    assert wait_until(lambda: view.terminal.scrollbar()[1] < at - 3, 3)
    assert set(map(len, view.selected_text().splitlines())) == {4}  # Still a block.
    QTest.mouseRelease(view, LEFT, pos=above)


def test_pasting(view, clipboard):
    clipboard.setText("one\r\ntwo")
    QTest.keyClick(view, Qt.Key.Key_V, CTRL)
    QTest.keyClick(view, Qt.Key.Key_Insert, SHIFT)
    right_click(view)
    assert view.typed_texts == ["one\rtwo"] * 3
    show(view, "\x1b[?2004htext")
    right_click(view)
    assert view.typed_texts[3].startswith("\x1b[200~one")
    drag(view, (0, 0), (3, 0))
    right_click(view)  # Copies, as something is selected.
    assert clipboard.text() == "text" and len(view.typed_texts) == 4


@pytest.mark.parametrize("urls, text", [
    (["file:///C:/a/日本.png"], "C:\\a\\日本.png"),
    (["file:///C:/a%20b/c.png"], '"C:\\a b\\c.png"'),
    (["file:///C:/%7B8A-1%7D.png", "file:///C:/x.txt"], '"C:\\{8A-1}.png" C:\\x.txt'),
    (["file://server/share/x.txt"], "\\\\server\\share\\x.txt"),
    (["https://example.com/a"], "https://example.com/a"),
])  # fmt: skip
def test_copied_files_are_pasted_as_paths(urls, text):
    data = QMimeData()
    data.setUrls([QUrl(url) for url in urls])
    assert _pasted_text(data) == text
    data.setText("the text")
    assert _pasted_text(data) == "the text"


def an_image():
    image = QImage(3, 2, QImage.Format.Format_RGB32)
    image.fill(QColor("#ff0000"))
    data = QMimeData()
    data.setImageData(image)
    return data


def test_image_without_a_file_is_saved_and_pasted_as_its_path():
    data, folder = an_image(), paths.PASTED_IMAGES_DIR
    first = _pasted_text(data).strip('"')
    image = QImage(first)
    assert (image.width(), image.height(), image.pixelColor(0, 0).name()) == (3, 2, "#ff0000")
    others = [folder / "notes.txt", folder / "in use.png"]
    for path in others:
        path.touch()
    for path in (first, *others):
        os.utime(path, (time.time() - 8 * 24 * 60 * 60,) * 2)
    with others[1].open():  # Windows does not delete it then.
        second = _pasted_text(data).strip('"')
    assert sorted(map(str, folder.iterdir())) == sorted([second, *map(str, others)])
    # With text, as of cells of a spreadsheet, that is what counts.
    data.setText("the text")
    assert _pasted_text(data) == "the text"


def test_image_that_cannot_be_saved(monkeypatch, tmp_path):
    (tmp_path / "file").touch()
    monkeypatch.setattr(paths, "PASTED_IMAGES_DIR", tmp_path / "file")
    assert _pasted_text(an_image()) == ""


def drop(view, data):
    """Whether it is taken, and what is done with it."""
    point, any_action = QPoint(50, 50), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
    enter = QDragEnterEvent(QPointF(point), any_action, data, LEFT, NONE)
    enter.ignore()
    QApplication.sendEvent(view, enter)
    if not enter.isAccepted():
        return None
    event = QDropEvent(QPointF(point), any_action, data, LEFT, NONE)
    QApplication.sendEvent(view, event)
    return event.dropAction()


def test_dropping_files_and_text(view):
    files, text, other = QMimeData(), QMimeData(), QMimeData()
    files.setUrls([QUrl("file:///C:/a%20b/c.png"), QUrl("file:///C:/x.txt")])
    text.setText("one\ntwo")
    other.setData("application/x-other", b"x")
    view.clearFocus()
    assert drop(view, files) == Qt.DropAction.CopyAction and view.hasFocus()
    show(view, "\x1b[?2004h")
    assert drop(view, text) == Qt.DropAction.CopyAction
    assert view.typed_texts == ['"C:\\a b\\c.png" C:\\x.txt', "\x1b[200~one\ntwo\x1b[201~"]
    assert drop(view, an_image()) and "pasted-images" in view.typed_texts[2]
    assert drop(view, other) is None and len(view.typed_texts) == 3
    preview = TerminalPreview(Appearance(), "")
    assert view.acceptDrops() and not preview.acceptDrops()
    preview.deleteLater()


def test_scrolling_with_the_wheel_and_back_by_typing(view):
    show(view, "".join(f"line {n}\r\n" for n in range(100)))
    total, bottom, shown = view.terminal.scrollbar()
    turn_wheel(view, 2)
    lines = 2 * QApplication.wheelScrollLines()
    assert view.terminal.scrollbar()[1] == bottom - lines
    show(view, "more\r\n")  # What is being read stays in place.
    assert view.terminal.scrollbar()[1] == bottom - lines
    QTest.keyClick(view, Qt.Key.Key_X)
    assert view.typed_texts == ["x"]
    assert view.terminal.scrollbar()[1] == bottom + 1


def test_wheel_in_programs(view):
    show(view, "\x1b[?1049h")
    turn_wheel(view, 1)
    assert view.typed_texts == ["\x1b[A" * QApplication.wheelScrollLines()]
    view.typed_texts.clear()
    show(view, "\x1b[?1000h\x1b[?1006h")
    turn_wheel(view, -1, cell(view, 4, 2))
    assert view.typed_texts == ["\x1b[<65;5;3M"]


def test_font_size_with_the_wheel(view):
    show(view, "".join(f"line {n}\r\n" for n in range(100)) + "\x1b[6 q")
    cols, place = view.terminal.cols, view.terminal.scrollbar()[1]
    for _ in range(4):  # Parts of a notch, as from a touchpad.
        turn_wheel(view, 0.5, modifiers=CTRL)
    assert view.font_size == 14 and view.terminal.cols < cols
    # It does not scroll, and the cursor stays as the program wants it.
    total, offset, shown = view.terminal.scrollbar()
    assert offset + shown == total and offset >= place and view.terminal.cursor.style == "bar"
    for notches, size in ((-50, 6), (100, 48), (-36, 12)):
        turn_wheel(view, notches, modifiers=CTRL)
        assert view.font_size == size
    assert view.own_font_size == 0 and view.terminal.cols == cols
    show(view, "\x1b[?1000h\x1b[?1006h")
    turn_wheel(view, 1, cell(view, 4, 2), CTRL)
    assert view.typed_texts == ["\x1b[<80;5;3M"] and view.font_size == 12
    turn_wheel(view, 1, modifiers=CTRL | SHIFT)
    assert view.font_size == 13 and len(view.typed_texts) == 1


def test_mouse_in_programs(view):
    show(view, "some text\x1b[?1002h\x1b[?1006h")
    drag(view, (1, 0), (5, 0))
    first, *moves, last = view.typed_texts
    assert first == "\x1b[<0;2;1M" and last == "\x1b[<0;6;1m"
    assert moves == ["\x1b[<32;4;1M", "\x1b[<32;6;1M"]
    assert view.selected_text() == ""
    drag(view, (0, 0), (3, 0), SHIFT)
    assert view.selected_text() == "some" and len(view.typed_texts) == 4


def test_scrollbar(view):
    assert view._slider() is None
    show(view, "".join(f"line {n}\r\n" for n in range(200)))
    slider = view._slider()
    assert slider.bottom() >= view.height() - 2
    QTest.mousePress(view, LEFT, pos=slider.center())
    move(view, slider.center() - QPoint(0, 1000), LEFT)
    QTest.mouseRelease(view, LEFT, pos=QPoint(slider.center().x(), 0))
    pause(50)
    assert view.terminal.scrollbar()[1] == 0 and view._slider().top() == 0
    middle = view.grab().toImage().pixelColor(
        view._slider().center() * view.devicePixelRatioF()
    )
    assert middle != QColor(BACKGROUND)
    assert view.selected_text() == "" and view.typed_texts == []

    QTest.mousePress(view, LEFT, pos=view._slider().center())
    show(view, "\x1b[?1049h")  # A program starts meanwhile, which has nothing to scroll.
    move(view, QPoint(slider.center().x(), 100), LEFT)
    QTest.mouseRelease(view, LEFT, pos=QPoint(slider.center().x(), 100))
    assert view._slider() is None


def test_keys(view):
    for key, modifiers in (
        (Qt.Key.Key_Tab, NONE), (Qt.Key.Key_Backtab, SHIFT), (Qt.Key.Key_Escape, NONE),
        (Qt.Key.Key_F5, NONE), (Qt.Key.Key_X, ALT), (Qt.Key.Key_Backspace, NONE),
    ):  # fmt: skip
        QTest.keyClick(view, key, modifiers)
    assert view.typed_texts == ["\t", "\x1b[Z", "\x1b", "\x1b[15~", "\x1bx", "\x7f"]
    assert view.hasFocus()


def test_control_characters_of_signs(view):
    for key, modifiers in (
        (Qt.Key.Key_Underscore, CTRL | SHIFT), (Qt.Key.Key_AsciiCircum, CTRL),
        (Qt.Key.Key_At, CTRL), (Qt.Key.Key_BracketRight, CTRL),
    ):  # fmt: skip
        QTest.keyClick(view, key, modifiers)
    assert view.typed_texts == ["\x1f", "\x1e", "\0", "\x1d"]


def test_ctrl_with_letters_that_are_not_latin(view, clipboard):
    clipboard.setText("pasted")
    for letter, key in ("Ф", "A"), ("М", "V"):  # Of the Russian layout.
        press = QEvent.Type.KeyPress
        QApplication.sendEvent(view, QKeyEvent(press, ord(letter), CTRL, 0, ord(key), 0, ""))
    assert view.typed_texts == ["\x01", "pasted"]


def test_the_answer_to_a_key_is_drawn_at_once(view):
    show(view, "> ")
    QTest.keyClick(view, Qt.Key.Key_X)
    QApplication.processEvents()  # A frame in which nothing has changed.
    view.feed("x")
    assert view._draw_timer.interval() == 0


def test_composed_text(view):
    show(view, "> ")
    QApplication.sendEvent(view, QInputMethodEvent("にほん", []))
    assert view.typed_texts == [] and len(colors(view, 3, 0)) > 1
    # Where the list of candidates goes.
    place = view.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    assert cell(view, 1, 0).x() < place.left() < cell(view, 2, 0).x()
    event = QInputMethodEvent("", [])
    event.setCommitString("日本")
    QApplication.sendEvent(view, event)
    pause(50)
    assert view.typed_texts == ["日本"]
    assert colors(view, 4, 0) == {BACKGROUND}


def test_focus_is_reported_if_asked_for(view):
    view.clearFocus()
    view.setFocus()
    assert view.typed_texts == []
    show(view, "\x1b[?1004h")
    view.clearFocus()
    view.setFocus()
    assert view.typed_texts == ["\x1b[O", "\x1b[I"]
