"""Choosing keyboard shortcuts, and pressing them in a real terminal."""

import PySide6QtAds as ads
import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest

from roomterm import settings, shortcuts
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.settings_dialog import SettingsDialog
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["cmd.exe"])


@pytest.fixture
def window():
    window = WindowManager(ProfileSet([SHELL], SHELL)).create_window()
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    window.show()
    assert wait_until(lambda: terminal.cwd)
    yield window
    window.manager.quit()
    pause(300)


def press(terminal, text):
    keys = QKeySequence(text)[0]
    QTest.keyClick(terminal, keys.key(), keys.keyboardModifiers())
    pause(150)


def record_input(terminal):
    typed = []
    # Not the reports of getting and losing the focus.
    terminal.typed.connect(
        lambda text: text in ("\x1b[I", "\x1b[O") or typed.append(text)
    )
    return typed


def texts(keys):
    return {command: each.toString() for command, each in keys.items() if not each.isEmpty()}


DEFAULTS = {
    "new_tab": "Ctrl+Shift+T", "split_right": "Ctrl+Shift+D", "split_down": "Ctrl+Shift+E",
    "close_pane": "Ctrl+Shift+W", "settings": "Ctrl+,",
}  # fmt: skip


@pytest.mark.parametrize("keys", ["Ctrl+A", "Ctrl+Z", "Ctrl+Left", "F5", "Alt+N", "Ctrl+Tab"])
def test_changed_keys_work_and_do_not_reach_the_shell(window, keys):
    typed = record_input(window.terminals()[0])
    settings.update({shortcuts.SETTING: {"new_tab": keys}})
    window.manager.apply_settings()
    first = window.terminals()[0]
    press(first, keys)
    assert len(window.terminals()) == 2 and typed == []
    # Also in a pane opened later, whose terminal was made in advance or not.
    second = next(t for t in window.terminals() if t is not first)
    assert wait_until(lambda: second.cwd)
    press(second, keys)
    assert len(window.terminals()) == 3
    press(second, "Ctrl+Shift+T")  # No longer a shortcut.
    assert len(window.terminals()) == 3


def test_unassigned_keys_still_reach_the_shell(window):
    typed = record_input(window.terminals()[0])
    press(window.terminals()[0], "Ctrl+A")
    (keys,) = typed
    assert keys.startswith("\x1b[65;")  # The virtual key, as the console asks for.


def test_unusable_saved_keys_are_ignored():
    settings.update({shortcuts.SETTING: {
        "new_tab": 5, "split_right": "A", "split_down": "Ctrl+C", "quit": "Ctrl+,", "close_pane": "",
        "gone": "F1",
    }})  # fmt: skip
    expected = {k: v for k, v in DEFAULTS.items() if k != "close_pane"}
    assert texts(shortcuts.load()) == expected


def test_settings_page(window):
    dialog = SettingsDialog(window, window.manager.profiles)
    page = dialog.pages[4]
    assert page.values() == {shortcuts.SETTING: {}}
    for keys in ("A", "Shift+A", "Ctrl+V"):
        page.edits["quit"].setKeySequence(QKeySequence(keys))
        assert page.edits["quit"].keySequence().isEmpty() and page.message.text()
    page.edits["restart"].setKeySequence(QKeySequence("Ctrl+Shift+T"))
    assert page.edits["new_tab"].keySequence().isEmpty()
    assert "New tab" in page.message.text()
    page.edits["sessions"].setKeySequence(QKeySequence("F9"))
    dialog.accept()
    expected = {"new_tab": "", "restart": "Ctrl+Shift+T", "sessions": "F9"}
    assert settings.get(shortcuts.SETTING, {}) == expected
    window.manager.apply_settings()
    assert window._commands["restart"].toolTip() == "Restart RoomTerm (Ctrl+Shift+T)"

    page = SettingsDialog(window, window.manager.profiles).pages[4]
    page._reset()
    assert texts(page._keys) == DEFAULTS and page.values() == {shortcuts.SETTING: {}}


def test_enter_with_modifiers_reaches_programs_that_know_it(window):
    terminal = window.terminals()[0]
    typed = record_input(terminal)
    # The shell would answer with a new prompt.
    terminal.typed.disconnect(terminal.session.write)
    # Like an older console. Others ask for the keys themselves, which are longer.
    terminal.feed("\x1b[?9001l")

    def press_all():
        typed.clear()
        for keys in ("Return", "Shift+Return", "Ctrl+Return", "Alt+Return"):
            press(terminal, keys)
        return list(typed)

    plain = ["\r", "\r", "\r", "\x1b\r"]
    assert press_all() == plain
    terminal.feed("\x1b[?u")  # What such a program asks when it starts.
    pause(100)
    assert press_all() == ["\r", "\x1b[13;2u", "\x1b[13;5u", "\x1b\r"]
    # The prompt of the shell.
    terminal.feed("\x1b]9;9;C:\\Windows\x1b\\")
    assert wait_until(lambda: terminal.cwd == "C:\\Windows")
    assert press_all() == plain
