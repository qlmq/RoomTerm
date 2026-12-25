"""The calls into libghostty-vt: its types, and what it sends to the shell."""

import ctypes

import pytest

from roomterm import ghostty_vt as vt
from roomterm.appearance import COLOR_SCHEMES


@pytest.fixture
def terminal():
    terminal = vt.Terminal(20, 5, replies.append, folders.append)
    terminal.set_colors(COLOR_SCHEMES["Campbell"])
    yield terminal
    terminal.close()
    replies.clear()
    folders.clear()


replies, folders = [], []

STRUCTS = {
    "GhosttyStyle": vt._Style, "GhosttyStyleColor": vt._StyleColor,
    "GhosttyRenderStateColors": vt._Colors, "GhosttyRenderStateCursor": vt._Cursor,
    "GhosttyRenderStateRowSelection": vt._RowSelection,
    "GhosttyRenderStateRowId": vt._RowId, "GhosttyCellsView": vt._CellsView,
    "GhosttyCodepointBuffer": vt._CodepointBuffer, "GhosttyString": vt._String,
    "GhosttyTerminalModeConfig": vt._Mode, "GhosttyTerminalScrollViewport": vt._Scroll,
    "GhosttyTerminalScrollbar": vt._Scrollbar, "GhosttyKeyEventWin32": vt._Win32Key,
    "GhosttyMousePosition": vt._MousePosition, "GhosttyMouseEncoderSize": vt._MouseSize,
    "GhosttyPoint": vt._Point, "GhosttyPointCoordinate": vt._Coordinate,
    "GhosttyGridRef": vt._GridRef, "GhosttySelection": vt._Selection,
    "GhosttySelectionGestureGeometry": vt._Geometry,
}  # fmt: skip


@pytest.mark.parametrize("name", STRUCTS)
def test_types_are_those_of_the_library(name):
    ours, theirs = STRUCTS[name], vt.TYPES[name]
    assert ctypes.sizeof(ours) == theirs["size"]
    offsets = [getattr(ours, field).offset for field, *_ in ours._fields_]
    expected = sorted(field["offset"] for field in theirs["fields"].values())
    assert [at for at in offsets if at in expected] == expected


def test_bits_of_a_cell_are_those_of_the_library():
    bits = vt.TYPES["GhosttyCell"]["bits"]
    names = ("content_tag", "content", "style_id", "wide")
    places = [(bits[name]["lsb"], bits[name]["width"]) for name in names]
    assert places == [(0, 2), (2, 24), (26, 16), (42, 2)]


def test_rows_have_the_text_and_its_look(terminal):
    terminal.write("a \x1b[1;31mred\x1b[0m\r\n日本é\r\n\x1b[44m\x1b[K".encode())
    _, rows = terminal.read_frame()
    plain, red = rows[0].runs
    assert (plain.start, plain.text, plain.fg) == (0, "a", 0xCCCCCC)
    assert (red.start, red.text, red.fg, red.flags) == (2, "red", 0xC50F1F, vt.BOLD)
    assert rows[1].runs[0].others == ((0, "日", 2), (2, "本", 2), (4, "é", 1))
    assert [(run.start, run.end, run.bg) for run in rows[2].runs] == [(0, 20, 0x0037DA)]


def test_faint_text_is_told_from_text_in_the_same_color(terminal):
    terminal.write(b"\x1b[2mfaint\x1b[m \x1b[38;2;108;108;108mgray")
    faint, *_, gray = terminal.read_frame()[1][0].runs
    assert (faint.text, faint.fg, faint.flags) == ("faint", 0x6C6C6C, vt.FAINT)
    assert (gray.text, gray.fg, gray.flags) == ("gray", 0x6C6C6C, 0)


def test_whether_pastes_are_told_from_typing(terminal):
    assert not terminal.tells_pastes
    terminal.write(b"\x1b[?2004h")
    assert terminal.tells_pastes and terminal.encode_paste("a\nb") == "\x1b[200~a\nb\x1b[201~"


def test_only_changed_rows_are_read(terminal):
    terminal.read_frame()
    assert terminal.read_frame() == (0, {})
    terminal.write(b"\x1b[3;1Hx")
    assert 2 in terminal.read_frame()[1]
    terminal.write(b"\x1b[5;1H\r\n\r\n")
    assert terminal.read_frame()[0] == 2


def test_lines_above_the_screen_are_kept_up_to_a_limit(terminal):
    terminal.write(b"".join(b"line %d\r\n" % n for n in range(12_000)))
    total, offset, shown = terminal.scrollbar()
    assert shown == 5 and offset == total - 5
    # The library drops whole blocks of lines.
    assert vt.SCROLLBACK_LINES * 0.9 < total < vt.SCROLLBACK_LINES * 1.2
    terminal.scroll(-3)
    assert terminal.scrollbar()[1] == offset - 3


def test_a_frame_is_shown_when_it_is_complete(terminal, monkeypatch):
    terminal.write(b"before\x1b[?2026h\rafter ")
    assert terminal.read_frame()[1][0].runs[0].text == "before"
    terminal.write(b"\x1b[?2026l")
    assert terminal.read_frame()[1][0].runs[0].text == "after"
    monkeypatch.setattr(vt, "_MAX_HOLD_S", 0)  # The program has crashed, say.
    terminal.write(b"\x1b[?2026h\rnever")
    assert terminal.read_frame()[1][0].runs[0].text == "never"


def test_questions_are_answered(terminal):
    terminal.write(b"\x1b[6n")
    assert replies == ["\x1b[1;1R"]
    terminal.write(b"\x1b[?u")  # See Terminal._knows_enter_keys.
    assert len(replies) == 1


def test_keys(terminal):
    def send(key, modifiers=0, native=(0, 0)):
        return terminal.encode_key(vt.KEYS[key], modifiers, native=native)

    assert send("arrow_up") == "\x1b[A" and send("c", vt.CTRL) == "\x03"
    terminal.write(b"\x1b[?1h")
    assert send("arrow_up") == "\x1bOA"
    terminal.write(b"\x1b[?9001h")  # The console wants the key, down and up.
    assert send("enter", vt.SHIFT, (13, 28)) == "\x1b[13;28;13;1;16;1_\x1b[13;28;13;0;16;1_"
    assert send("arrow_up", 0, (38, 0x148)) == "\x1b[38;72;0;1;256;1_\x1b[38;72;0;0;256;1_"


def test_pasted_text_cannot_run_commands(terminal):
    assert terminal.encode_paste("a\r\nb") == "a\rb"
    terminal.write(b"\x1b[?2004h")
    assert terminal.encode_paste("a\r\nb\x1b[201~").count("\x1b") == 2
    assert terminal.encode_paste("日本").strip("\x1b[]~0123") == "日本"
