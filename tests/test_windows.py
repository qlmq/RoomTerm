"""Several windows in one process, and starting RoomTerm while it is running."""

import subprocess
import sys
from functools import partial

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from roomterm import lifetime, window_manager
from roomterm.session_store import load_session
from roomterm.single_instance import SingleInstance
from common import BELOW, RIGHT, TAB, actions, docks, focus, in_use, pane, shells_run, titles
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
        assert other.focused_pane() in docks(other)
        before, elsewhere = len(window.terminals()), len(other.terminals())
        QTest.keyClick(pane(window, 1).widget(), Qt.Key.Key_T, CTRL_SHIFT)
        assert wait_until(lambda: len(window.terminals()) == before + 1)
        assert len(other.terminals()) == elsewhere


def test_new_pane_is_the_current_one_at_once(two):
    for window in list(two.windows):  # Also in the one that is not active.
        dock = window.add_pane(TAB)
        assert window.focused_pane() is dock


@pytest.fixture
def panes(window):
    """To the right of "a", "b" is above the tabs "c", "d" and "e"."""
    for name, area in ("a", TAB), ("b", RIGHT), ("c", BELOW), ("d", TAB), ("e", TAB):
        window.add_pane(area).setWindowTitle(name)
    pause(50)
    return window


def close_with_the_keyboard(dock):
    QTest.keyClick(dock.widget(), Qt.Key.Key_W, CTRL_SHIFT)


def end_shell(dock):
    dock.widget().finished.emit(0)


@pytest.mark.parametrize("close", [close_with_the_keyboard, end_shell])
def test_after_a_pane_the_next_one_has_the_keyboard(panes, close):
    focus(panes, pane(panes, "d"))
    # First the tab in its place, and then the pane used before.
    for name in "ecba":
        close(panes.focused_pane())
        assert wait_until(lambda: in_use(panes) == name), name
    end_shell(pane(panes, "a"))
    assert wait_until(lambda: not docks(panes)) and panes.focused_pane() is None


def test_panes_that_the_library_moves_keep_the_keyboard(panes):
    for name in "bce":
        focus(panes, pane(panes, name))
    end_shell(pane(panes, "b"))  # The group below takes its place.
    assert wait_until(lambda: in_use(panes) == "e")
    for name in "ca":  # As by dragging them.
        beside = pane(panes, "e").dockAreaWidget()
        panes.dock_manager.addDockWidget(BELOW, pane(panes, name), beside)
        assert wait_until(lambda: in_use(panes) == "e"), name


def test_shell_that_ends_in_a_window_behind(two):
    behind = two.windows[-1]
    two.bring_to_front(two.windows[0])
    assert wait_until(lambda: not behind.isActiveWindow())
    end_shell(pane(behind, 2))
    assert wait_until(lambda: len(docks(behind)) == 1)
    assert behind.focused_pane() is pane(behind, 1)
    two.bring_to_front(behind)
    assert wait_until(lambda: in_use(behind) == "second")


def test_what_is_closed_is_kept_only_until_it_is_destroyed(two):
    first, second = two.windows
    destroyed = []
    dock = second.add_pane(TAB)
    for name, thing in {"pane": dock, "window": first}.items():
        thing.destroyed.connect(partial(destroyed.append, name))
    dock.closeDockWidget()
    first.close()
    assert lifetime._kept
    assert wait_until(lambda: sorted(destroyed) == ["pane", "window"] and not lifetime._kept)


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


def move(dock, to):
    """Choose it from the context menu of the tab. Returns what else that offered."""
    tab, position = dock.tabWidget(), QPoint(5, 5)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position, tab.mapToGlobal(position))
    QApplication.sendEvent(tab, event)
    menu = QApplication.activePopupWidget()
    submenu = actions(menu)["Move to another window"].menu()
    windows = {text: action.isEnabled() for text, action in actions(submenu).items() if text}
    menu.close()  # As a click does, too, before anything else.
    actions(submenu)[to].trigger()
    return windows


@pytest.mark.parametrize("floating", [False, True])
def test_moved_pane_goes_on_running(two, floating):
    first, second = two.windows
    second.name = "R&D"
    dock = first.add_pane(TAB)
    dock.setWindowTitle("Shell (2)")
    if floating:
        dock.setFloating()
    focus(first, dock)
    assert wait_until(lambda: shells_run(first))
    terminal, pid, sizes = dock.widget(), dock.widget().session.pid, []
    terminal.session.write("set KEPT=yes& ping -n 2 127.0.0.1 >nul& echo done-%OS%\r")
    terminal.resized.connect(lambda *size: sizes.append(size))
    assert move(dock, to="R&&D") == {"R&&D": True, "New window": True}

    assert len(docks(first)) == 1 and not first.dock_manager.floatingWidgets()
    assert sorted(titles(second)) == ["Shell", "Shell (2)", "second"]
    assert wait_until(lambda: QApplication.activeWindow() is second and terminal.hasFocus())
    assert second.focused_pane().widget() is terminal and terminal.session.pid == pid
    assert wait_until(lambda: "done-Windows_NT" in terminal.terminal.text())
    terminal.session.write("echo kept-%KEPT%\r")
    assert wait_until(lambda: "kept-yes" in terminal.terminal.text())
    assert len(sizes) == 1  # No size in between, which programs would see.

    # The other window goes on with the pane that is left there.
    assert first.focused_pane() is pane(first, 1)
    two.bring_to_front(first)
    assert wait_until(pane(first, 1).widget().hasFocus)
    terminal.session.write("exit\r")
    assert wait_until(lambda: len(docks(second)) == 2)
    assert titles(first) == ["first"]


def test_moving_to_a_new_window_and_the_last_pane(two, start, tmp_path):
    first, second = two.windows
    move(pane(second, 2), to="New window")
    new = two.windows[-1]
    assert [len(window.terminals()) for window in two.windows] == [1, 1, 1]
    assert wait_until(new.isActiveWindow)

    # Without names, the windows go by their panes. Another new one would only replace
    # this one.
    windows = move(pane(first, 1), to="Shell")
    assert windows == {"Shell": True, "second": True, "New window": False}
    assert two.windows == [second, new] and not first.isVisible()
    assert sorted(titles(new)) == ["Shell", "first"]
    pane(new, 1).closeDockWidget()  # Reopened here, not where it came from.
    new.reopen_pane()
    assert wait_until(lambda: shells_run(new))
    two.quit()
    windows = start(restore=True).windows
    assert [sorted(titles(window)) for window in windows] == [["second"], ["Shell", "first"]]


def test_pane_that_closes_while_choosing_where_to_move_it(two):
    second = two.windows[1]
    dock = pane(second, 2)
    menu = second._create_move_menu(dock, second)
    dock.closeDockWidget()
    pause(50)
    actions(menu)["New window"].trigger()
    assert len(two.windows) == 2 and titles(second) == ["second"]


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
    first.listen(asked.append)
    assert wait_until(lambda: asked and second.poll() is not None)
    pause(200)
    assert (second.returncode, asked) == (0, [None])

    # Once it is closing, the next start runs by itself.
    first.release()
    third = subprocess.run([sys.executable, "-c", ASK, str(tmp_path)], timeout=20)
    assert third.returncode == 1
    assert len(asked) == 1
