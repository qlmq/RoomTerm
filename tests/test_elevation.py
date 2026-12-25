"""Windows of the administrator, without really asking for the rights."""

import ctypes
import subprocess
from dataclasses import replace
from secrets import token_hex

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QInputDialog, QMessageBox

from roomterm import elevation
from roomterm.claude_sessions import ClaudeSession
from roomterm.session_library import NAMED, WINDOW_CLOSED
from roomterm.session_store import SavedPane, SavedWindow, load_session
from common import OTHER, RIGHT, actions, pane, toolbar_items
from qt_wait import pause, wait_until


@pytest.fixture(autouse=True)
def without_rights(monkeypatch):
    """Whoever runs the tests."""
    monkeypatch.setattr(elevation, "is_admin", lambda: False)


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


def test_request_survives_the_command_line():
    pane = SavedPane("pane-1", '日本 "語"', "Shell", "C:\\with space\\", "claude", 'a\n"下書き"')
    window = SavedWindow(b"\0\1", b"\2" * 5000, [pane], "pane-1", name="名前")
    for request in (
        elevation.Request(),
        elevation.Request(shell='My "own" shell\\'),
        elevation.Request(windows=[window, window], replaces=1234),
    ):
        line = subprocess.list2cmdline(["x", *elevation.to_arguments(request)])
        assert elevation.from_arguments(split(line)[1:]) == request


def test_request_that_would_be_too_long():
    """Without the text for the input boxes, rather than losing all windows."""
    panes = [
        SavedPane("pane-1", "Shell", "Shell", "C:\\", "claude", token_hex(30_000)),
        SavedPane("pane-2", "Shell", "Shell", "C:\\", "claude", None, "next step"),
    ]
    window = SavedWindow(b"\0\1", b"\2" * 5000, panes)
    arguments = elevation.to_arguments(elevation.Request(windows=[window]))
    assert len(subprocess.list2cmdline(arguments)) < 32_000
    (found,) = elevation.from_arguments(arguments).windows
    assert found == replace(window, panes=[
        replace(pane, draft=None, suggestion=None) for pane in panes
    ])  # fmt: skip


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


def test_reopening_one_of_several_windows(start, requests, claude, monkeypatch):
    manager = start()
    first, second = open_window(manager), open_window(manager)
    manager.name_window(first, "Session")
    pane(first, 1).setWindowTitle("this one")
    claude["is_busy"] = True
    questions, answers = [], [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args: (questions.append(args[2]), answers.pop(0))[1]
    )
    manager.reopen_elevated(first)
    assert requests == [] and "working in: this one\nReopening" in questions[0]
    manager.reopen_elevated(first)
    (state,) = requests[0].windows
    assert (state.name, state.session) == ("Session", None)
    manager.hand_over(first)  # Without asking again.
    assert manager.windows == [second] and answers == []
    kinds = sorted(session.kind for session in manager.library.sessions())
    assert kinds == sorted([NAMED, WINDOW_CLOSED])


def test_taking_over_may_fail(start, monkeypatch):
    manager = start()
    window = open_window(manager)
    dialog = QInputDialog(window)
    dialog.setModal(True)
    dialog.show()
    manager.hand_over(window)
    assert manager.windows == [window] and window.isVisible()
    dialog.close()

    monkeypatch.setattr(elevation, "_TAKE_OVER_TIMEOUT_S", 0.1)
    # The window cannot answer: its own thread is waiting.
    assert not elevation.take_over(int(window.winId()))
    assert elevation.take_over(0)  # Closed by the user in the meantime.


def test_declined_or_failed_start_changes_nothing(start, monkeypatch):
    manager = start()
    window = open_window(manager)
    started, shown, errors = [], [], [1223, 5]

    def execute(info):
        started.append(info._obj)
        ctypes.set_last_error(errors.pop(0))
        return 0

    monkeypatch.setattr(elevation._shell32, "ShellExecuteExW", execute)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[2]))
    for warnings in (0, 1):  # Declining needs no message.
        manager.open_elevated(window, OTHER)
        assert started[-1].lpVerb == "runas" and "--shell=Other" in started[-1].lpParameters
        assert len(shown) == warnings
    assert manager.windows == [window] and window.isVisible()


CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier


def click_shell(window, held=Qt.KeyboardModifier.NoModifier):
    """Click the button of the other shell. Returns the number of panes in each window."""
    QTest.mouseClick(toolbar_items(window)["Other"], Qt.MouseButton.LeftButton, held)
    pause(20)
    return [len(w.terminals()) for w in window.manager.windows]


def test_opening_from_a_shell_button(start, requests):
    window = open_window(start())
    assert click_shell(window, CTRL) == [1]
    assert requests == [elevation.Request(shell="Other")]
    assert click_shell(window) == [2]
    assert click_shell(window, ALT) == [3]
    first, tab, split = (pane(window, number) for number in (1, 2, 3))
    assert tab.dockAreaWidget() is first.dockAreaWidget() is not split.dockAreaWidget()
    assert click_shell(window, SHIFT) == [3, 1]
    for dock in (tab, split, pane(window.manager.windows[1], 1)):
        assert dock.widget().profile is OTHER
    assert "Ctrl+click" in toolbar_items(window)["Other"].toolTip()
    actions(window._create_shell_menu(OTHER))["Open as administrator"].trigger()
    assert requests == [elevation.Request(shell="Other")] * 2
    assert "Reopen window as administrator" in actions(window.title_bar._logo.menu())
    assert window.title_bar._shield.isHidden() and window.windowTitle() == "RoomTerm"


def test_without_user_account_control_nothing_is_offered(start, monkeypatch):
    # Every window has the rights then.
    monkeypatch.setattr(elevation, "is_admin", lambda: True)
    window = open_window(start())
    menu = actions(window.title_bar._logo.menu())
    assert "Reopen window as administrator" not in menu and "Sessions..." in menu
    assert "Open as administrator" not in actions(window._create_shell_menu(OTHER))
    assert "Ctrl+click" not in toolbar_items(window)["Other"].toolTip()
    assert click_shell(window, CTRL) == [2]
    assert click_shell(window, CTRL | SHIFT) == [2, 1]


def test_elevated_windows_are_marked_and_not_saved(start, tmp_path, monkeypatch):
    monkeypatch.setattr(elevation, "is_admin", lambda: True)
    manager = start(is_elevated=True)
    manager.open_window(OTHER)
    window = manager.windows[0]
    assert window.terminals()[0].profile is OTHER
    assert window.windowTitle() == "Administrator: RoomTerm"
    assert not window.title_bar._shield.isHidden()
    menu = actions(window.title_bar._logo.menu())
    assert "Sessions..." not in menu and "Restart RoomTerm" in menu

    dock = window.add_pane(RIGHT)
    dock.setFloating()
    floating = dock.window()
    assert wait_until(lambda: floating.windowTitle() == "Administrator: Other (2)")
    dock.setWindowTitle("Renamed")
    assert wait_until(lambda: floating.windowTitle() == "Administrator: Renamed")

    # Nothing is saved: neither now and then, nor when a window is closed, nor at the end.
    manager.autosave()
    manager.open_window()
    manager.windows[-1].close()
    manager.quit(restart=True)
    assert manager.restart_requested
    assert [pane.title for pane in manager.last_states[0].panes] == ["Other", "Renamed"]
    assert not list(tmp_path.glob("session*"))
