"""Several windows in one process, and starting RoomTerm while it is running."""

import subprocess
import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from roomterm import window_manager
from roomterm.session_store import load_session
from roomterm.single_instance import SingleInstance
from common import RIGHT, focus, pane
from qt_wait import pause, wait_until

CTRL_SHIFT = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def two(start):
    """A manager with windows of one and two panes, titled by the first pane's tab."""
    manager = start()
    for index, name in enumerate(("first", "second")):
        manager.open_window()
        window = manager.windows[-1]
        window.setGeometry(100 + 520 * index, 150, 500, 300)
        pane(window, 1).setWindowTitle(name)
        assert wait_until(lambda: QApplication.activeWindow() is window)
    window.add_pane(RIGHT)
    pause(50)
    return manager


def names(windows):
    return [pane(window, 1).windowTitle() for window in windows]


def saved_names(tmp_path):
    windows = load_session(tmp_path / "session.json")
    return [next(p.title for p in w.panes if p.id == "pane-1") for w in windows]


def test_quit_restores_all_windows(two, start):
    geometry = [window.geometry() for window in two.windows]
    closed = []
    two.last_window_closed.connect(lambda: closed.append(True))
    manager = two
    for _ in range(2):  # The positions do not drift.
        manager.quit()
        assert manager.windows == [] and closed == [True]
        manager = start(restore=True)
        pause(50)
        assert names(manager.windows) == ["first", "second"]
        assert [len(window.terminals()) for window in manager.windows] == [1, 2]
        assert [window.geometry() for window in manager.windows] == geometry


def test_closed_window_is_not_restored(two, tmp_path, monkeypatch):
    monkeypatch.setattr(window_manager, "CLOSED_TOGETHER_S", 0)
    first, second = two.windows
    sessions = [terminal.session for terminal in first.terminals()]
    first.close()
    assert two.windows == [second] and second.isVisible()
    assert all(session._closed for session in sessions)
    second.close()
    assert saved_names(tmp_path) == ["second"]


def test_windows_closed_together_are_all_restored(two, tmp_path):
    for window in list(two.windows):
        window.close()
    assert saved_names(tmp_path) == ["first", "second"]


def test_autosave(two, tmp_path):
    path = tmp_path / "session.json"
    two.autosave()
    assert saved_names(tmp_path) == ["first", "second"]
    path.unlink()
    two.autosave()  # Nothing has changed.
    assert not path.exists()
    two.windows[0].close()
    two.autosave()
    assert saved_names(tmp_path) == ["second"]


def test_each_window_has_its_own_focus_and_shortcuts(two):
    for name in ("first", "second"):
        window = two.windows[names(two.windows).index(name)]
        other = next(w for w in two.windows if w is not window)
        focus(window, pane(window, 1))
        assert QApplication.activeWindow() is window and two.windows[-1] is window
        assert other.focused_pane().dockManager() is other.dock_manager
        before, elsewhere = len(window.terminals()), len(other.terminals())
        QTest.keyClick(pane(window, 1).widget(), Qt.Key.Key_T, CTRL_SHIFT)
        assert wait_until(lambda: len(window.terminals()) == before + 1)
        assert len(other.terminals()) == elsewhere


def test_shortcuts_work_in_a_detached_pane_also_when_restored(two, start):
    def press_in_detached(window):
        dock, panes = pane(window, 2), len(window.terminals())
        assert dock.isInFloatingContainer()
        focus(window, dock)
        QTest.keyClick(dock.widget(), Qt.Key.Key_T, CTRL_SHIFT)
        assert wait_until(lambda: len(window.terminals()) == panes + 1)

    pane(two.windows[-1], 2).setFloating()
    press_in_detached(two.windows[-1])
    two.quit()
    press_in_detached(start(restore=True).windows[-1])


ASK = "import sys, pathlib; from roomterm.single_instance import SingleInstance; " \
      "sys.exit(SingleInstance(pathlib.Path(sys.argv[1])).claim())"


def test_second_start_asks_the_running_one_for_a_window(tmp_path):
    first = SingleInstance(tmp_path)
    assert first.claim()
    # Started while the first one is not ready yet: waits for it.
    second = subprocess.Popen([sys.executable, "-c", ASK, str(tmp_path)])
    pause(1000)
    assert second.poll() is None
    asked = []
    first.listen(lambda: asked.append(True))
    assert wait_until(lambda: asked and second.poll() is not None)
    pause(200)
    assert (second.returncode, asked) == (0, [True])

    # Once it is closing, the next start runs by itself.
    first.release()
    third = subprocess.run([sys.executable, "-c", ASK, str(tmp_path)], timeout=20)
    assert third.returncode == 1
    assert len(asked) == 1
