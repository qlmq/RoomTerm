"""Windows of the administrator, without really asking for the rights."""

import ctypes
import subprocess

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QInputDialog, QMessageBox

from roomterm import elevation
from roomterm.claude_sessions import ClaudeSession
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.session_library import EXIT, NAMED, WINDOW_CLOSED
from roomterm.session_store import SavedPane, SavedWindow, load_session
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["cmd.exe"])
OTHER = ShellProfile("Other shell", ["cmd.exe"])


@pytest.fixture(autouse=True)
def without_rights(monkeypatch):
    """Whoever runs the tests."""
    monkeypatch.setattr(elevation, "is_admin", lambda: False)


@pytest.fixture
def start(tmp_path):
    managers = []

    def start_(is_elevated=False):
        path = None if is_elevated else tmp_path / "session.json"
        manager = WindowManager(ProfileSet([SHELL, OTHER], SHELL), path, is_elevated)
        managers.append(manager)
        return manager

    yield start_
    for manager in managers:
        manager.quit()
    pause(300)


@pytest.fixture
def requests(monkeypatch):
    """What would have been started."""
    made = []
    monkeypatch.setattr(elevation, "start", lambda request, _parent: made.append(request))
    return made


@pytest.fixture
def claude(monkeypatch):
    """Pretend that it runs in every shell; the test may change the session."""
    session = {"cwd": "C:\\", "command": "claude --resume x", "is_busy": False}
    monkeypatch.setattr(
        "roomterm.window_manager.find_sessions",
        lambda pids: {pid: ClaudeSession(**session) for pid in pids},
    )
    return session


def open_window(manager):
    manager.open_window()
    window = manager.windows[-1]
    assert wait_until(window.shells)
    return window


def menu_texts(menu):
    return [action.text() for action in menu.actions() if action.isVisible()]


def test_request_survives_the_command_line():
    pane = SavedPane("pane-1", '日本 "語"', "Shell", "C:\\with space\\", "claude")
    window = SavedWindow(b"\0\1", b"\2" * 5000, [pane], "pane-1", name="名前")
    for request in (
        elevation.Request(),
        elevation.Request(shell='My "own" shell\\'),
        elevation.Request(windows=[window, window], replaces=1234),
    ):
        line = subprocess.list2cmdline(["x", *elevation.to_arguments(request)])
        assert elevation.from_arguments(split(line)[1:]) == request


def split(line):
    """As Windows does for a program."""
    split_ = ctypes.windll.shell32.CommandLineToArgvW
    split_.restype = ctypes.POINTER(ctypes.c_wchar_p)
    count = ctypes.c_int()
    found = split_(ctypes.c_wchar_p(line), ctypes.byref(count))
    return found[: count.value]


def test_reopening_waits_for_the_other_process(start, requests, claude, tmp_path):
    manager = start()
    window = open_window(manager)
    window.name = "Name"
    manager.reopen_elevated(window)
    (request,) = requests
    (state,) = request.windows
    assert request.replaces == int(window.winId())
    assert (state.name, state.panes[0].command) == ("Name", "claude --resume x")
    assert window.isVisible()  # The user may still decline.

    session = window.terminals()[0].session
    elevation._user32.PostMessageW(request.replaces, elevation.TAKE_OVER_MESSAGE, 0, 0)
    assert wait_until(lambda: not manager.windows)
    assert session._closed
    # The next start opens the pane without the conversation, which the history keeps.
    (saved,) = load_session(tmp_path / "session.json")
    assert (saved.panes[0].cwd, saved.panes[0].command) == ("C:\\", None)
    kept = {s.kind: s.windows[0].panes[0].command for s in manager.library.sessions()}
    assert kept == {WINDOW_CLOSED: "claude --resume x"}


def test_reopening_one_of_several_windows(start, requests):
    manager = start()
    first, second = open_window(manager), open_window(manager)
    manager.name_window(first, "Session")
    manager.reopen_elevated(first)
    (state,) = requests[0].windows
    assert (state.name, state.session) == ("Session", None)
    manager.hand_over(first)
    assert manager.windows == [second]
    kinds = sorted(session.kind for session in manager.library.sessions())
    assert kinds == sorted([NAMED, WINDOW_CLOSED])
    assert EXIT not in kinds


def test_window_with_a_dialog_is_not_taken_over(start, monkeypatch):
    manager = start()
    window = open_window(manager)
    dialog = QInputDialog(window)
    dialog.setModal(True)
    dialog.show()
    manager.hand_over(window)
    assert manager.windows == [window] and window.isVisible()
    dialog.close()


def test_take_over_gives_up(start, monkeypatch):
    window = open_window(start())
    monkeypatch.setattr(elevation, "_TAKE_OVER_TIMEOUT_S", 0.1)
    # The window cannot answer: its own thread is waiting.
    assert not elevation.take_over(int(window.winId()))
    assert elevation.take_over(0)  # Closed by the user in the meantime.


def test_asks_before_interrupting_claude(start, requests, claude, monkeypatch):
    manager = start()
    window, other = open_window(manager), open_window(manager)
    claude["is_busy"] = True
    questions, answers = [], [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args: (questions.append(args[2]), answers.pop(0))[1]
    )
    window.dock_manager.dockWidgetsMap()["pane-1"].setWindowTitle("this one")
    manager.reopen_elevated(window)
    assert requests == [] and "this one" in questions[0] and "Shell" not in questions[0]
    manager.reopen_elevated(window)
    assert len(requests) == 1
    claude["is_busy"] = False


@pytest.mark.parametrize("error, warnings", [(1223, 0), (5, 1)])
def test_declined_or_failed_start_changes_nothing(start, monkeypatch, error, warnings):
    manager = start()
    window = open_window(manager)
    started, shown = [], []

    def execute(info):
        started.append(info._obj)
        ctypes.set_last_error(error)
        return 0

    monkeypatch.setattr(elevation._shell32, "ShellExecuteExW", execute)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[2]))
    manager.open_elevated(window, OTHER)
    assert started[0].lpVerb == "runas" and '"--shell=Other shell"' in started[0].lpParameters
    assert len(shown) == warnings
    assert manager.windows == [window] and window.isVisible()


def click_shell(window, *modifiers):
    """Click the button of the other shell. Returns the number of panes in each window."""
    held = Qt.KeyboardModifier.NoModifier
    for modifier in modifiers:
        held |= modifier
    button = window.title_bar._shells.itemAt(1).widget()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton, held)
    pause(100)
    return [len(w.terminals()) for w in window.manager.windows]


CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier


def test_modifier_keys_on_shell_buttons(start, requests):
    window = open_window(start())
    first = window.dock_manager.findDockWidget("pane-1")
    assert click_shell(window, CTRL) == [1]
    assert requests == [elevation.Request(shell="Other shell")]
    assert click_shell(window) == [2]
    assert window.dock_manager.findDockWidget("pane-2").dockAreaWidget() is first.dockAreaWidget()
    assert click_shell(window, ALT) == [3]
    split = window.dock_manager.findDockWidget("pane-3")
    assert split.dockAreaWidget() is not first.dockAreaWidget()
    assert click_shell(window, SHIFT) == [3, 1]
    assert window.manager.windows[1].terminals()[0].profile is OTHER
    assert len(requests) == 1
    assert "Ctrl+click" in window.title_bar._shells.itemAt(1).widget().toolTip()


def test_ctrl_click_with_the_rights_opens_a_tab(start, requests, monkeypatch):
    monkeypatch.setattr(elevation, "is_admin", lambda: True)
    window = open_window(start(is_elevated=True))
    assert click_shell(window, CTRL) == [2]
    assert click_shell(window, CTRL, SHIFT) == [2, 1]
    assert requests == []
    assert "Ctrl+click" not in window.title_bar._shells.itemAt(1).widget().toolTip()


def test_menus(start, requests, monkeypatch):
    manager = start()
    window = open_window(manager)
    assert "Reopen window as administrator" in menu_texts(window.title_bar._logo.menu())
    assert window.title_bar._shield.isHidden()
    menu = window._create_shell_menu(OTHER)
    next(a for a in menu.actions() if a.text() == "Open as administrator").trigger()
    assert requests == [elevation.Request(shell="Other shell")]
    assert window.windowTitle() == "RoomTerm"

    # Without User Account Control, every window has the rights: nothing to offer.
    monkeypatch.setattr(elevation, "is_admin", lambda: True)
    window = open_window(manager)
    assert "Reopen window as administrator" not in menu_texts(window.title_bar._logo.menu())
    assert "Open as administrator" not in menu_texts(window._create_shell_menu(OTHER))
    assert "Sessions..." in menu_texts(window.title_bar._logo.menu())


def test_elevated_windows_are_marked_and_not_saved(start, tmp_path, monkeypatch):
    monkeypatch.setattr(elevation, "is_admin", lambda: True)
    manager = start(is_elevated=True)
    manager.open_window(OTHER)
    window = manager.windows[0]
    assert window.terminals()[0].profile is OTHER
    assert window.windowTitle() == "Administrator: RoomTerm"
    assert not window.title_bar._shield.isHidden()
    texts = menu_texts(window.title_bar._logo.menu())
    assert "Sessions..." not in texts and "Restart RoomTerm" in texts

    dock = window.add_pane(ads.RightDockWidgetArea)
    dock.setFloating()
    floating = dock.window()
    assert wait_until(lambda: floating.windowTitle() == "Administrator: Shell")
    dock.setWindowTitle("Renamed")
    assert wait_until(lambda: floating.windowTitle() == "Administrator: Renamed")

    manager.autosave()
    manager.quit(restart=True)
    assert manager.restart_requested
    assert [pane.title for pane in manager.last_states[0].panes] == ["Other shell", "Renamed"]
    assert not list(tmp_path.glob("session*"))
