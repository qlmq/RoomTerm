"""The font size of single panes. That with the wheel is in test_terminal_view.py."""

import ctypes

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from roomterm import settings, shortcuts
from roomterm.session_store import window_from_json, window_to_json
from common import BELOW, RIGHT, TAB, docks, focus, pane, toolbar_items
from qt_wait import pause, wait_until

CTRL = Qt.KeyboardModifier.ControlModifier
KEY = Qt.Key


@pytest.fixture
def window(window):
    for area, name in ((TAB, "a"), (RIGHT, "b"), (BELOW, "c")):
        window.add_pane(area).setWindowTitle(name)
    assert wait_until(lambda: all(terminal.cwd for terminal in window.terminals()))
    focus(window, pane(window, "b"))
    return window


def sizes(window):
    return {dock.windowTitle(): dock.widget().font_size for dock in docks(window)}


def set_keys(window, **keys):
    settings.update({shortcuts.SETTING: keys})
    window.manager.apply_settings()


def use_layout(window, monkeypatch, sign):
    """One where the key with the + types this without Shift."""
    monkeypatch.setattr(ctypes.windll.user32, "MapVirtualKeyW", lambda *_: ord(sign) if sign else 0)
    window.manager.apply_settings()


def test_keys_change_only_the_current_pane(window, monkeypatch):
    use_layout(window, monkeypatch, "=")
    terminal, typed = pane(window, "b").widget(), []
    terminal.typed.connect(typed.append)
    cols = terminal.terminal.cols
    for key, held, size in (
        (KEY.Key_Equal, CTRL, 13), (KEY.Key_Plus, CTRL, 14),
        (KEY.Key_Plus, CTRL | Qt.KeyboardModifier.KeypadModifier, 15),
        (KEY.Key_Minus, CTRL, 14), (KEY.Key_0, CTRL, 12), (KEY.Key_Minus, CTRL, 11),
    ):  # fmt: skip
        QTest.keyClick(terminal, key, held)
        assert sizes(window) == {"a": 12, "b": size, "c": 12}
        assert (terminal.terminal.cols < cols) == (size > 12)
    assert typed == []
    window.add_pane(TAB).setWindowTitle("new")  # Next to it, but like the others.
    settings.update({"font_size": 16})
    window.manager.apply_settings()
    assert sizes(window) == {"a": 16, "b": 11, "c": 16, "new": 16}
    focus(window, pane(window, "b"))
    window._commands["zoom_reset"].trigger()
    assert set(sizes(window).values()) == {16}


def test_plus_without_shift_depends_on_the_layout(window, monkeypatch):
    terminal = pane(window, "b").widget()

    def zooms_with(key):
        before = terminal.font_size
        QTest.keyClick(terminal, key, CTRL)
        return terminal.font_size == before + 1

    use_layout(window, monkeypatch, ";")  # As in the Japanese one.
    assert zooms_with(KEY.Key_Semicolon) and zooms_with(KEY.Key_Plus)
    assert not zooms_with(KEY.Key_Equal)
    set_keys(window, quit="Ctrl+;")  # The user's choice goes first.
    window._commands["quit"].triggered.disconnect()
    assert not zooms_with(KEY.Key_Semicolon) and zooms_with(KEY.Key_Plus)
    set_keys(window, zoom_in="Ctrl+F7")
    assert not zooms_with(KEY.Key_Semicolon) and not zooms_with(KEY.Key_Plus)
    assert zooms_with(KEY.Key_F7)
    set_keys(window)
    for sign in "+", "":  # As in the German one, and if Windows does not know.
        use_layout(window, monkeypatch, sign)
        assert zooms_with(KEY.Key_Plus) and not zooms_with(KEY.Key_Semicolon)


def test_buttons(window):
    names = "Increase font size", "Decrease font size", "Reset font size"
    window.manager.show_toolbar(["zoom_in", "zoom_out", "zoom_reset"])
    pause(0)
    for name, size in zip((names[0], names[0], names[1], names[2]), (13, 14, 13, 12)):
        QTest.mouseClick(toolbar_items(window)[name], Qt.MouseButton.LeftButton)
        assert sizes(window) == {"a": 12, "b": size, "c": 12}
    for dock in docks(window):
        dock.closeDockWidget()
    pause(30)
    window._commands["zoom_in"].trigger()  # Nothing to do without a pane.


def test_size_stays_with_the_pane(window, start):
    pane(window, "b").widget().set_font_size(20)
    pane(window, "c").widget().set_font_size(9)
    window.move_pane(pane(window, "c"))
    other = window.manager.windows[-1]
    assert sizes(other) == {"c": 9}
    pane(window, "b").closeDockWidget()
    pause(30)
    window.reopen_pane()
    assert sizes(window) == {"a": 12, "b": 20}
    window.manager.quit()
    settings.update({"font_size": 14})
    first, second = start(restore=True).windows
    assert sizes(first) | sizes(second) == {"a": 14, "b": 20, "c": 9}


@pytest.mark.parametrize("size", [0, -5, 5, 900, "large", None, [9]])
def test_unusable_saved_size(window, size):
    saved = window_to_json(window.state({}))
    first, second, third = saved["panes"]
    first["font_size"], third["font_size"] = size, 18
    del second["font_size"]  # From before panes had one.
    again = window.manager.create_window()
    again.restore(window_from_json(saved))
    again.show()
    assert sizes(again) == {"a": 12, "b": 12, "c": 18}
