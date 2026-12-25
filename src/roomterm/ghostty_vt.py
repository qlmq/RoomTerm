"""The state of a terminal screen, kept by libghostty-vt.

`Terminal` interprets the output of a shell and turns keys and mouse events into what
the shell expects. It draws nothing: `read_frame` tells the rows that changed. The C API
is described at https://lib.ghostty.org/vt/1.1.0/.

Not thread-safe; callbacks are called from within `write`.
"""

from __future__ import annotations

import ctypes
import json
import re
import time
from collections.abc import Callable
from ctypes import POINTER, Structure, Union, byref, c_bool, c_char_p, c_double, c_float
from ctypes import c_int, c_int64, c_size_t, c_uint8, c_uint16, c_uint32, c_uint64
from ctypes import c_void_p, sizeof
from pathlib import Path
from typing import Any, NamedTuple

SCROLLBACK_LINES = 10_000

# How long a program may keep the screen from changing while it draws a frame.
_MAX_HOLD_S = 1.0

BOLD, ITALIC, FAINT, _BLINK, _INVERSE, _INVISIBLE, STRIKEOUT, OVERLINE = (
    1 << bit for bit in range(8)
)
UNDERLINE = 0b111 << 8

SHIFT, CTRL, ALT = 1, 2, 4

MOUSE_PRESS, MOUSE_RELEASE, MOUSE_MOVE = 0, 1, 2
MOUSE_LEFT, MOUSE_RIGHT, MOUSE_MIDDLE, WHEEL_UP, WHEEL_DOWN = 1, 2, 3, 4, 5

_CURSOR_STYLES = ("bar", "block", "underline", "hollow")

_MODE_SYNCHRONIZED = 2026
_MODE_GRAPHEMES = 2027  # An emoji made of several others is one character.
_MODE_FOCUS = 1004
_MODE_WIN32_INPUT = 9001
_MODE_BRACKETED_PASTE = 2004


class _Rgb(Structure):
    _fields_ = [("r", c_uint8), ("g", c_uint8), ("b", c_uint8)]


class _StyleColor(Structure):
    _fields_ = [("tag", c_uint8), ("value", c_uint8 * 3)]


class _Style(Structure):
    _fields_ = [
        ("fg", _StyleColor), ("bg", _StyleColor), ("underline", _StyleColor),
        ("flags", c_uint16), ("reserved", c_uint16),
    ]  # fmt: skip


class _Colors(Structure):
    _fields_ = [
        ("size", c_size_t), ("bg", _Rgb), ("fg", _Rgb), ("cursor", _Rgb),
        ("cursor_has_value", c_bool), ("palette", _Rgb * 256),
    ]  # fmt: skip


class _Cursor(Structure):
    _fields_ = [
        ("size", c_size_t), ("in_view", c_bool), ("x", c_uint16), ("y", c_uint16),
        ("wide_tail", c_bool), ("visible", c_bool), ("blinking", c_bool),
        ("password_input", c_bool), ("style", c_int),
    ]  # fmt: skip


class _RowSelection(Structure):
    _fields_ = [("size", c_size_t), ("start", c_uint16), ("end", c_uint16)]


class _RowId(Structure):
    _fields_ = [("bits", c_uint64 * 2)]


class _CellsView(Structure):
    _fields_ = [("ptr", POINTER(c_uint64)), ("len", c_size_t)]


class _CodepointBuffer(Structure):
    _fields_ = [("ptr", POINTER(c_uint32)), ("cap", c_size_t), ("len", c_size_t)]


class _String(Structure):
    _fields_ = [("ptr", c_char_p), ("len", c_size_t)]


class _Mode(Structure):
    _fields_ = [("mode", c_uint16), ("value", c_bool)]


class _Scroll(Structure):
    _fields_ = [("tag", c_int), ("value", c_int64), ("padding", c_uint64)]


class _Scrollbar(Structure):
    _fields_ = [("total", c_uint64), ("offset", c_uint64), ("len", c_uint64)]


class _Win32Key(Structure):
    _fields_ = [
        ("virtual_key", c_uint16), ("scan_code", c_uint16), ("extended", c_bool),
        ("has_unicode_char", c_bool), ("unicode_char", c_uint16),
    ]  # fmt: skip


class _MousePosition(Structure):
    _fields_ = [("x", c_float), ("y", c_float)]


class _MouseSize(Structure):
    _fields_ = [("size", c_size_t)] + [
        (name, c_uint32)
        for name in ("screen_width", "screen_height", "cell_width", "cell_height",
                     "top", "bottom", "right", "left")
    ]  # fmt: skip


class _Coordinate(Structure):
    _fields_ = [("x", c_uint16), ("y", c_uint32)]


class _PointValue(Union):
    _fields_ = [("coordinate", _Coordinate), ("padding", c_uint64 * 2)]


class _Point(Structure):
    _fields_ = [("tag", c_int), ("value", _PointValue)]


class _GridRef(Structure):
    _fields_ = [("node", c_void_p), ("x", c_uint16), ("y", c_uint16)]


class _Selection(Structure):
    _fields_ = [("start", _GridRef), ("end", _GridRef), ("rectangle", c_bool)]


class _Position(Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


class _Geometry(Structure):
    _fields_ = [
        ("columns", c_uint32), ("cell_width", c_uint32), ("padding_left", c_uint32),
        ("screen_height", c_uint32),
    ]  # fmt: skip


_WriteCallback = ctypes.CFUNCTYPE(None, c_void_p, c_void_p, POINTER(c_uint8), c_size_t)
_PlainCallback = ctypes.CFUNCTYPE(None, c_void_p, c_void_p)
_HoldCallback = ctypes.CFUNCTYPE(None, c_void_p, c_void_p, c_bool)

_dll = ctypes.CDLL(str(Path(__file__).with_name("vendor") / "ghostty-vt.dll"))


def _function(name: str, result: Any, *arguments: Any) -> Any:
    function = getattr(_dll, "ghostty_" + name)
    function.restype, function.argtypes = result, arguments
    return function


def _setter(name: str) -> Any:
    return _function(name, c_int, c_void_p, c_int, c_void_p)


_type_json = _function("type_json", c_char_p)
_free = _function("free", None, c_void_p, c_void_p, c_size_t)

_terminal_new = _function(
    "terminal_new", c_int, c_void_p, POINTER(c_void_p), c_uint16, c_uint16
)
_terminal_free = _function("terminal_free", None, c_void_p)
_terminal_set = _setter("terminal_set")
_terminal_get = _setter("terminal_get")
_terminal_write = _function("terminal_vt_write", None, c_void_p, c_char_p, c_size_t)
_terminal_resize = _function(
    "terminal_resize", c_int, c_void_p, c_uint16, c_uint16, c_uint32, c_uint32
)
_terminal_scroll = _function("terminal_scroll_viewport", c_int, c_void_p, _Scroll)
_terminal_grid_ref = _function(
    "terminal_grid_ref", c_int, c_void_p, _Point, POINTER(_GridRef)
)

_state_update = _function("render_state_update", c_int, c_void_p, c_void_p)
_state_get = _setter("render_state_get")
_state_clean = _function("render_state_clean", c_int, c_void_p)
_rows_next = _function("render_state_row_iterator_next", c_bool, c_void_p)
_row_get = _setter("render_state_row_get")
_cells_select = _function("render_state_row_cells_select", c_int, c_void_p, c_uint16)
_cells_get = _setter("render_state_row_cells_get")

_encoder_set = _setter("key_encoder_set")
_encoder_sync = _function("key_encoder_set_from_terminal", c_int, c_void_p, c_void_p)
_encoder_encode = _function(
    "key_encoder_encode", c_int, c_void_p, c_void_p, c_char_p, c_size_t, POINTER(c_size_t)
)
_key_set_action = _function("key_event_set_action", c_int, c_void_p, c_int)
_key_set_key = _function("key_event_set_key", c_int, c_void_p, c_int)
_key_set_mods = _function("key_event_set_mods", c_int, c_void_p, c_uint16)
_key_set_text = _function("key_event_set_utf8", c_int, c_void_p, _String)
_key_set_unshifted = _function(
    "key_event_set_unshifted_codepoint", c_int, c_void_p, c_uint32
)
_key_set_win32 = _function("key_event_set_win32", c_int, c_void_p, _Win32Key)

_mouse_set = _setter("mouse_encoder_set")
_mouse_sync = _function("mouse_encoder_set_from_terminal", c_int, c_void_p, c_void_p)
_mouse_encode = _function(
    "mouse_encoder_encode", c_int, c_void_p, c_void_p, c_char_p, c_size_t, POINTER(c_size_t)
)
_mouse_set_action = _function("mouse_event_set_action", c_int, c_void_p, c_int)
_mouse_set_button = _function("mouse_event_set_button", c_int, c_void_p, c_int)
_mouse_clear_button = _function("mouse_event_clear_button", c_int, c_void_p)
_mouse_set_mods = _function("mouse_event_set_mods", c_int, c_void_p, c_uint16)
_mouse_set_position = _function("mouse_event_set_position", c_int, c_void_p, _MousePosition)

_paste_encode = _function(
    "paste_encode", c_int, c_char_p, c_size_t, c_bool, c_char_p, c_size_t, POINTER(c_size_t)
)

_gesture_free = _function("selection_gesture_free", None, c_void_p, c_void_p)
_gesture_event_new = _function(
    "selection_gesture_event_new", c_int, c_void_p, POINTER(c_void_p), c_int
)
_gesture_event_set = _setter("selection_gesture_event_set")
_gesture_event = _function(
    "selection_gesture_event", c_int, c_void_p, c_void_p, c_void_p, POINTER(_Selection)
)
_gesture_get = _function(
    "selection_gesture_get", c_int, c_void_p, c_void_p, c_int, c_void_p
)

_formatter_new = _function(
    "formatter_terminal_new", c_int, c_void_p, POINTER(c_void_p), c_void_p
)
_formatter_set = _setter("formatter_set")
_formatter_format = _function(
    "formatter_format_alloc", c_int, c_void_p, c_void_p, POINTER(c_void_p), POINTER(c_size_t)
)
_formatter_free = _function("formatter_free", None, c_void_p)

# What the `Terminal` creates once, and how to free it.
_PARTS = (
    "render_state", "render_state_row_iterator", "render_state_row_cells",
    "key_encoder", "key_event", "mouse_encoder", "mouse_event", "selection_gesture",
)  # fmt: skip
_part_new = {
    name: _function(name + "_new", c_int, c_void_p, POINTER(c_void_p)) for name in _PARTS
}
_part_free = {
    name: _function(name + "_free", None, c_void_p)
    for name in _PARTS
    if name != "selection_gesture"
}
_gesture_event_free = _function("selection_gesture_event_free", None, c_void_p)


# What the library knows about its own types, among them the numbers of the keys.
TYPES: dict[str, Any] = json.loads(_type_json())["types"]
KEYS: dict[str, int] = {
    name.lower(): number for name, number in TYPES["GhosttyKey"]["values"].items()
}


def _check(result: int) -> None:
    if result != 0:
        raise OSError(f"libghostty-vt failed with {result}")


def _sized(kind: type[Structure]) -> Any:
    return kind(size=sizeof(kind))


def _rgb(color: str) -> _Rgb:
    return _Rgb(*bytes.fromhex(color.removeprefix("#")))


def _number(color: _Rgb) -> int:
    return color.r << 16 | color.g << 8 | color.b


class Run(NamedTuple):
    """Neighboring cells of a row that look the same."""

    start: int
    end: int
    fg: int  # Colors are 0xRRGGBB.
    bg: int
    flags: int
    text: str  # One character per cell, a space for those in `others`.
    others: tuple[tuple[int, str, int], ...]  # Not ASCII: column, text, cells.


class Row(NamedTuple):
    runs: tuple[Run, ...]
    selected: tuple[int, int] | None  # The first and the last column.


class Cursor(NamedTuple):
    x: int
    y: int
    style: str
    is_shown: bool
    is_blinking: bool


class Terminal:
    def __init__(
        self, cols: int, rows: int,
        on_reply: Callable[[str], None], on_folder: Callable[[str], None],
    ) -> None:  # fmt: skip
        """`on_reply` gets answers to the shell's questions, `on_folder` its folder."""
        self.cols, self.rows = cols, rows
        self._on_reply, self._on_folder = on_reply, on_folder
        # Whether the program can tell Shift+Enter from Enter. Those that can ask for
        # the keys of the kitty keyboard protocol. They get no answer: Windows answers
        # another question they ask along with it at once, so ours often comes too late,
        # and the keys would be the ones or the others by chance. But they understand
        # single keys of the protocol all the same.
        self._knows_enter_keys = False
        self._held_since: float | None = None
        self._ids: list[int] = []
        self._colors, self._cursor = _sized(_Colors), _sized(_Cursor)
        self._handle = c_void_p()
        _check(_terminal_new(None, byref(self._handle), cols, rows))
        self._parts: dict[str, c_void_p] = {}
        for name in _PARTS:
            self._parts[name] = part = c_void_p()
            _check(_part_new[name](None, byref(part)))
        self._state = self._parts["render_state"]
        # Kept, or they would be freed while the library still calls them.
        self._callbacks = {
            2: _WriteCallback(self._reply),
            26: _PlainCallback(self._folder_told),
            42: _HoldCallback(self._hold),
        }
        for option, callback in self._callbacks.items():
            self._set(option, ctypes.cast(callback, c_void_p))
        self._set(28, byref(c_size_t(-1)))  # Limited by the lines only.
        self._set(29, byref(c_size_t(SCROLLBACK_LINES)))
        # The console has no scrollback of its own to take lines back from.
        self._set(41, byref(c_bool(False)))
        self._set(34, byref(_Mode(_MODE_GRAPHEMES, True)))
        self.write(b"\x1b[?%dh" % _MODE_GRAPHEMES)

    def close(self) -> None:
        if not self._handle:
            return
        _gesture_free(self._parts.pop("selection_gesture"), self._handle)
        for name, part in self._parts.items():
            _part_free[name](part)
        _terminal_free(self._handle)
        self._handle = c_void_p()

    # Output

    def write(self, data: bytes) -> None:
        _terminal_write(self._handle, data, len(data))

    def _reply(self, _terminal, _userdata, data, length: int) -> None:
        reply = ctypes.string_at(data, length)
        if re.fullmatch(rb"\x1b\[\?\d+u", reply):
            self._knows_enter_keys = True
        else:
            self._on_reply(reply.decode("utf-8", "replace"))

    def _folder_told(self, _terminal, _userdata) -> None:
        self._knows_enter_keys = False  # The program has ended: this is the prompt.
        folder = _String()
        if self._get(13, folder):
            self._on_folder(
                ctypes.string_at(folder.ptr, folder.len).decode("utf-8", "replace")
            )

    def _hold(self, _terminal, _userdata, is_held: bool) -> None:
        if is_held:
            _state_update(self._state, self._handle)
        self._held_since = time.monotonic() if is_held else None

    # Settings

    def set_colors(self, scheme: dict[str, Any]) -> None:
        self._set(12, byref(_rgb(scheme["foreground"])))
        self._set(13, byref(_rgb(scheme["background"])))
        self._set(14, byref(_rgb(scheme["cursor"])))
        palette = (_Rgb * 256)()
        self._get(25, palette)
        for index, color in enumerate(scheme["ansi"]):
            palette[index] = _rgb(color)
        self._set(15, byref(palette))

    def set_cursor(self, style: str, is_blinking: bool) -> None:
        """The cursor for programs that do not choose one."""
        self._set(23, byref(c_int(_CURSOR_STYLES.index(style))))
        self._set(24, byref(c_bool(is_blinking)))

    def resize(self, cols: int, rows: int, cell_width: int, cell_height: int) -> None:
        self.cols, self.rows = cols, rows
        _check(_terminal_resize(self._handle, cols, rows, cell_width, cell_height))

    def _set(self, option: int, value: Any) -> None:
        _check(_terminal_set(self._handle, option, value))

    def _get(self, data: int, value: Any) -> bool:
        return _terminal_get(self._handle, data, byref(value)) == 0

    def _mode(self, number: int) -> bool:
        mode = _Mode(number)
        return self._get(37, mode) and mode.value

    @property
    def tells_pastes(self) -> bool:
        """Whether the program can tell a paste from typing: no line of it is entered."""
        return self._mode(_MODE_BRACKETED_PASTE)

    @property
    def tracks_mouse(self) -> bool:
        value = c_bool()
        return self._get(11, value) and value.value

    @property
    def tracks_focus(self) -> bool:
        return self._mode(_MODE_FOCUS)

    @property
    def is_alternate_screen(self) -> bool:
        screen = c_int()
        return self._get(6, screen) and screen.value == 1

    # Scrolling

    def scroll(self, lines: int) -> None:
        _terminal_scroll(self._handle, _Scroll(2, lines))

    def scroll_to(self, line: int) -> None:
        _terminal_scroll(self._handle, _Scroll(3, line))

    def scroll_to_bottom(self) -> None:
        _terminal_scroll(self._handle, _Scroll(1))

    def scrollbar(self) -> tuple[int, int, int]:
        """All lines, the first one shown, and how many are shown."""
        bar = _Scrollbar()
        self._get(9, bar)
        return bar.total, bar.offset, bar.len

    # Drawing

    def read_frame(self, all_rows: bool = False) -> tuple[int, dict[int, Row]]:
        """The rows to draw since the last call, and by how many the others moved up."""
        held_since = self._held_since
        if held_since is not None and time.monotonic() - held_since > _MAX_HOLD_S:
            self._set(35, byref(_Mode(_MODE_SYNCHRONIZED, False)))
            held_since = self._held_since = None
        if held_since is None:
            _state_update(self._state, self._handle)
        _state_get(self._state, 19, byref(self._colors))
        _state_get(self._state, 18, byref(self._cursor))
        iterator = self._parts["render_state_row_iterator"]
        _state_get(self._state, 4, byref(iterator))
        rows, ids = {}, []
        row_id, is_dirty = _RowId(), c_bool()
        while _rows_next(iterator):
            _row_get(iterator, 7, byref(row_id))
            ids.append(row_id.bits[0] << 64 | row_id.bits[1])
            _row_get(iterator, 1, byref(is_dirty))
            if all_rows or is_dirty.value:
                rows[len(ids) - 1] = self._read_row(iterator)
        _state_clean(self._state)
        moved = 0
        if len(ids) == len(self._ids) and ids[0] != self._ids[0]:
            if ids[0] in self._ids:
                moved = self._ids.index(ids[0])
            elif self._ids[0] in ids:
                moved = -ids.index(self._ids[0])
        self._ids = ids
        return moved, rows

    @property
    def is_held(self) -> bool:
        return self._held_since is not None

    @property
    def background(self) -> int:
        return _number(self._colors.bg)

    @property
    def cursor_color(self) -> int:
        has_own = self._colors.cursor_has_value
        return _number(self._colors.cursor if has_own else self._colors.fg)

    @property
    def cursor(self) -> Cursor:
        """As of the last `read_frame`."""
        cursor = self._cursor
        return Cursor(
            cursor.x - cursor.wide_tail, cursor.y, _CURSOR_STYLES[cursor.style],
            cursor.visible and cursor.in_view, cursor.blinking,
        )  # fmt: skip

    def _read_row(self, iterator: c_void_p) -> Row:
        view = _CellsView()
        _row_get(iterator, 5, byref(view))
        raw = view.ptr[: view.len]
        cells = self._parts["render_state_row_cells"]
        _row_get(iterator, 3, byref(cells))
        selection = _sized(_RowSelection)
        is_selected = _row_get(iterator, 4, byref(selection)) == 0
        runs = []
        # A cell's bits: 0-1 what it has, 2-25 the character or color, 26-41 the style,
        # 42-43 the width. Another version of the library may change them; a test tells.
        start, end = 0, len(raw)
        while start < end:
            first = raw[start]
            style = first >> 26 & 0xFFFF
            if first & 2:  # Only a background color.
                kind = first & 0x3FFFFFF
                stop = start + 1
                while stop < end and raw[stop] & 0x3FFFFFF == kind:
                    stop += 1
                bg = first >> 2 & 0xFFFFFF
                if first & 1:  # Red comes first there.
                    bg = (bg & 0xFF) << 16 | bg & 0xFF00 | bg >> 16
                else:
                    bg = _number(self._colors.palette[bg & 0xFF])
                runs.append(Run(start, stop, 0, bg, 0, "", ()))
                start = stop
                continue
            characters, others = [], []
            stop = start
            while stop < end:
                cell = raw[stop]
                if cell >> 26 & 0xFFFF != style or cell & 2:
                    break
                code = cell >> 2 & 0x1FFFFF
                if 32 < code < 127 and not cell & 1:
                    characters.append(chr(code))
                else:
                    characters.append(" ")
                    if code > 32:
                        text = self._read_grapheme(cells, stop) if cell & 1 else chr(code)
                        others.append((stop, text, 2 if cell >> 42 & 3 == 1 else 1))
                stop += 1
            text = "".join(characters).rstrip()
            fg, bg, flags = self._read_style(cells, start) if style else self._plain
            if text or others or bg != self.background or flags:
                runs.append(Run(start, stop, fg, bg, flags, text, tuple(others)))
            start = stop
        selected = (selection.start, selection.end) if is_selected else None
        return Row(tuple(runs), selected)

    @property
    def _plain(self) -> tuple[int, int, int]:
        return _number(self._colors.fg), self.background, 0

    def _read_style(self, cells: c_void_p, column: int) -> tuple[int, int, int]:
        style = _Style()
        _cells_select(cells, column)
        _cells_get(cells, 2, byref(style))
        fg, bg, _ = self._plain
        fg, bg, flags = self._color(style.fg, fg), self._color(style.bg, bg), style.flags
        if flags & _INVERSE:
            fg, bg = bg, fg
        if flags & _INVISIBLE:
            fg = bg
        elif flags & FAINT:
            fg = (fg & 0xFEFEFE) + (bg & 0xFEFEFE) >> 1
        # Only what makes a difference for drawing, or for `claude_input`.
        return fg, bg, flags & (BOLD | ITALIC | FAINT | STRIKEOUT | OVERLINE | UNDERLINE)

    def _color(self, color: _StyleColor, default: int) -> int:
        if color.tag == 0:
            return default
        value = color.value
        if color.tag == 1:
            return _number(self._colors.palette[value[0]])
        return value[0] << 16 | value[1] << 8 | value[2]

    def _read_grapheme(self, cells: c_void_p, column: int) -> str:
        buffer = (c_uint32 * 32)()
        codepoints = _CodepointBuffer(buffer, len(buffer))
        _cells_select(cells, column)
        _cells_get(cells, 4, byref(codepoints))
        return "".join(map(chr, buffer[: min(codepoints.len, len(buffer))]))

    # Input

    def encode_key(
        self, key: int, modifiers: int, text: str = "", unshifted: str = "",
        native: tuple[int, int] = (0, 0),
    ) -> str:  # fmt: skip
        """What pressing and releasing a key sends. `key` is one of `KEYS`; `native` is
        the virtual key and the scan code Windows gives it, if known."""
        is_enter = key in (KEYS["enter"], KEYS["numpad_enter"])
        if is_enter and modifiers & (SHIFT | CTRL) and self._knows_enter_keys:
            return f"\x1b[13;{1 + _kitty_modifiers(modifiers)}u"
        encoder, event = self._parts["key_encoder"], self._parts["key_event"]
        _encoder_sync(encoder, self._handle)
        # As Windows Terminal does. The console turns the keys into what the program
        # wants, and programs that read keys get all of it, such as Shift+Enter.
        is_win32 = self._mode(_MODE_WIN32_INPUT)
        _encoder_set(encoder, 9, byref(c_bool(is_win32)))
        if is_enter and not is_win32:  # An older console, which has only one Enter.
            modifiers &= ALT
        data = text.encode("utf-8", "replace")
        _key_set_key(event, key)
        _key_set_mods(event, modifiers)
        _key_set_text(event, _String(data, len(data)))
        _key_set_unshifted(event, ord(unshifted) if unshifted else 0)
        virtual_key, scan_code = native
        _key_set_win32(
            event, _Win32Key(virtual_key & 0xFF, scan_code & 0xFF, bool(scan_code & 0x100))
        )
        result = b""
        for action in (1, 0) if is_win32 else (1,):
            _key_set_action(event, action)
            result += _encoded(_encoder_encode, encoder, event)
        return result.decode("utf-8", "replace")

    def encode_mouse(
        self, action: int, button: int, modifiers: int, x: float, y: float,
        size: tuple[int, int, int, int],
    ) -> str:  # fmt: skip
        """`x` and `y` are pixels; `size` is that of the screen and of a cell."""
        encoder, event = self._parts["mouse_encoder"], self._parts["mouse_event"]
        _mouse_sync(encoder, self._handle)
        _mouse_set(encoder, 3, byref(_MouseSize(sizeof(_MouseSize), *size)))
        _mouse_set(encoder, 4, byref(c_bool(bool(button) and action != MOUSE_RELEASE)))
        _mouse_set(encoder, 5, byref(c_bool(True)))  # Moves within a cell do not count.
        _mouse_set_action(event, action)
        if button:
            _mouse_set_button(event, button)
        else:
            _mouse_clear_button(event)
        _mouse_set_mods(event, modifiers)
        _mouse_set_position(event, _MousePosition(x, y))
        return _encoded(_mouse_encode, encoder, event).decode("latin-1")

    def encode_paste(self, text: str) -> str:
        """Without control characters, which could run commands."""
        data = text.replace("\r\n", "\n").encode("utf-8", "replace")
        # The library changes its input.
        source = ctypes.create_string_buffer(data, len(data) + 1)
        buffer = ctypes.create_string_buffer(len(data) + 32)
        written = c_size_t()
        _check(
            _paste_encode(
                source, len(data), self._mode(_MODE_BRACKETED_PASTE),
                buffer, len(buffer), byref(written),
            )  # fmt: skip
        )
        return buffer.raw[: written.value].decode("utf-8", "replace")

    # Selection

    def start_selection(
        self, col: int, row: int, x: float, y: float, repeat_ms: int, distance: float
    ) -> None:
        """At a click; another one soon after it selects the word, then the line."""
        self.clear_selection()
        self._select(0, col, row, x, y, {
            3: c_double(distance), 4: c_uint64(time.monotonic_ns()),
            5: c_uint64(repeat_ms * 1_000_000),
        })  # fmt: skip

    def extend_selection(
        self, col: int, row: int, x: float, y: float, cell_width: int, height: int,
        is_rectangle: bool,
    ) -> int:  # fmt: skip
        """Returns the direction to keep scrolling in: -1, 0 or 1."""
        geometry = _Geometry(self.cols, cell_width, 0, height)
        self._select(2, col, row, x, y, {8: c_bool(is_rectangle), 9: geometry})
        direction = c_int()
        gesture = self._parts["selection_gesture"]
        _gesture_get(gesture, self._handle, 3, byref(direction))
        return (0, -1, 1)[direction.value]

    def end_selection(self, col: int, row: int) -> None:
        self._select(1, col, row, 0, 0, {})

    def _select(
        self, kind: int, col: int, row: int, x: float, y: float, options: dict[int, Any]
    ) -> None:
        event, ref = c_void_p(), _GridRef()
        point = _Point(1, _PointValue(_Coordinate(col, row)))
        if _terminal_grid_ref(self._handle, point, byref(ref)) != 0:
            return
        _check(_gesture_event_new(None, byref(event), kind))
        try:
            _gesture_event_set(event, 1, byref(ref))
            if kind != 1:
                _gesture_event_set(event, 2, byref(_Position(x, y)))
            for option, value in options.items():
                _gesture_event_set(event, option, byref(value))
            selection = _Selection()
            gesture = self._parts["selection_gesture"]
            result = _gesture_event(gesture, self._handle, event, byref(selection))
            if kind != 1:
                self._set(22, byref(selection) if result == 0 else None)
        finally:
            _gesture_event_free(event)

    def clear_selection(self) -> None:
        self._set(22, None)

    def selected_text(self) -> str:
        selection = _Selection()
        return self._text(selection) if self._get(31, selection) else ""

    def text(self) -> str:
        """Of all lines, for tests and debugging."""
        return self._text(None)

    def _text(self, selection: _Selection | None) -> str:
        formatter, data, length = c_void_p(), c_void_p(), c_size_t()
        _check(_formatter_new(None, byref(formatter), self._handle))
        try:
            _formatter_set(formatter, 1, byref(c_int(0)))
            _formatter_set(formatter, 2, byref(c_bool(True)))
            _formatter_set(formatter, 3, byref(c_bool(True)))
            _formatter_set(formatter, 4, byref(selection) if selection else None)
            _check(_formatter_format(formatter, None, byref(data), byref(length)))
            text = ctypes.string_at(data, length.value).decode("utf-8", "replace")
            _free(None, data, length.value)
            return text
        finally:
            _formatter_free(formatter)


def _encoded(encode: Any, encoder: c_void_p, event: c_void_p) -> bytes:
    buffer, written = ctypes.create_string_buffer(128), c_size_t()
    if encode(encoder, event, buffer, len(buffer), byref(written)) != 0:
        return b""
    return buffer.raw[: written.value]


def _kitty_modifiers(modifiers: int) -> int:
    return (
        bool(modifiers & SHIFT) + 2 * bool(modifiers & ALT) + 4 * bool(modifiers & CTRL)
    )
