"""The questions before closing panes and windows, restarting and quitting."""

import ctypes
from ctypes import wintypes

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QLabel, QMessageBox

from roomterm import settings, window_manager
from roomterm.claude_sessions import ClaudeSession
from roomterm.main_window import WM_ENDSESSION, WM_QUERYENDSESSION
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.session_store import load_session
from roomterm.settings_dialog import SettingsDialog
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["cmd.exe"])
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture
def busy(monkeypatch):
    """The process IDs of the shells in which Claude Code is working."""
    pids = set()
    monkeypatch.setattr(
        "roomterm.window_manager.find_sessions",
        lambda shells: {p: ClaudeSession("C:\\", "claude", True) for p in shells if p in pids},
    )
    return pids


@pytest.fixture
def questions(monkeypatch):
    """What was asked. The answer is No, until the test changes `answer`."""

    class Questions(list):
        answer = NO

        def during(self):
            """Called while the question is shown."""

    asked = Questions()

    def question(_parent, _title, text, *_):
        asked.append(text)
        asked.during()
        return asked.answer

    monkeypatch.setattr(QMessageBox, "question", question)
    return asked


@pytest.fixture
def manager(tmp_path, busy, questions):
    manager = WindowManager(ProfileSet([SHELL], SHELL), tmp_path / "session.json")
    yield manager
    busy.clear()
    settings.update({settings.CONFIRM_QUIT: False})
    manager.quit()
    pause(300)


def open_window(manager, *titles):
    window = manager.create_window()
    area = None
    for title in titles:
        dock = window.add_pane(ads.CenterDockWidgetArea, beside=area)
        dock.setWindowTitle(title)
        area = dock.dockAreaWidget()
    window.show()
    assert wait_until(lambda: len(window.shells()) == len(titles))
    return window


def pane(window, title):
    return next(d for d in window.dock_manager.dockWidgetsMap().values() if d.windowTitle() == title)


def titles(window):
    return sorted(d.windowTitle() for d in window.dock_manager.dockWidgetsMap().values())


def work_in(busy, *docks):
    busy.update(dock.widget().session.pid for dock in docks)


def click_close_button(window, dock):
    dock.tabWidget().findChild(QAbstractButton, "tabCloseButton").click()


def middle_click(window, dock):
    QTest.mouseClick(dock.tabWidget().findChild(QLabel), Qt.MouseButton.MiddleButton)


def use_shortcut(window, dock):
    window.focused_pane = lambda: dock
    window._commands["close_pane"].trigger()
    del window.focused_pane


def use_menu(window, dock, text="Close"):
    menu = window._create_tab_menu(dock.tabWidget())
    actions = {action.text(): action for action in menu.actions()}
    actions[text].trigger()


@pytest.mark.parametrize("close", [click_close_button, middle_click, use_shortcut, use_menu])
def test_closing_a_pane_asks_if_claude_is_working_in_it(close, manager, busy, questions):
    window = open_window(manager, "idle", "working")
    work_in(busy, pane(window, "working"))
    close(window, pane(window, "working"))
    pause(100)
    (question,) = questions
    assert question.startswith("Claude Code is still working in: working\n")
    assert titles(window) == ["idle", "working"]
    questions.answer = YES
    close(window, pane(window, "working"))
    pause(100)
    assert titles(window) == ["idle"]
    close(window, pane(window, "idle"))
    pause(100)
    assert titles(window) == [] and len(questions) == 2


def test_panes_closed_together_are_confirmed_together(manager, busy, questions):
    window = open_window(manager, "a", "b", "c", "d")
    work_in(busy, pane(window, "b"), pane(window, "c"))
    use_menu(window, pane(window, "a"), "Close Others")
    pause(100)
    assert len(questions) == 1 and "b" in questions[0].split("\n")[0] and len(titles(window)) == 4

    for name in ("c", "d"):  # A detached window with two tabs.
        pane(window, name).setFloating()
    window.dock_manager.addDockWidgetTabToArea(pane(window, "d"), pane(window, "c").dockAreaWidget())
    pause(200)
    detached = pane(window, "c").dockAreaWidget().window()
    assert detached is pane(window, "d").dockAreaWidget().window() and detached is not window
    detached.close()
    pause(100)
    assert len(questions) == 2 and "working in: c\n" in questions[1]
    assert len(titles(window)) == 4 and detached.isVisible()
    questions.answer = YES
    detached.close()
    pause(200)
    assert titles(window) == ["a", "b"]
    use_menu(window, pane(window, "a"), "Close Others")
    pause(100)
    assert titles(window) == ["a"] and len(questions) == 4


def test_shell_may_end_while_being_asked(manager, busy, questions):
    window = open_window(manager, "a", "b")
    work_in(busy, pane(window, "b"))
    questions.answer = YES
    questions.during = lambda: (pane(window, "b").widget().finished.emit(0), pause(100))
    middle_click(window, pane(window, "b"))
    pause(100)
    assert titles(window) == ["a"] and len(questions) == 1


def test_closing_a_window_asks_about_its_own_panes(manager, busy, questions):
    first, second = open_window(manager, "first"), open_window(manager, "second")
    work_in(busy, pane(second, "second"))
    first.close()
    assert questions == [] and manager.windows == [second]
    third = open_window(manager, "third")
    second.close()
    assert second.isVisible() and manager.windows == [second, third]
    assert "Closing interrupts it" in questions[0]
    questions.answer = YES
    second.close()
    assert manager.windows == [third] and len(questions) == 2
    third.close()  # Nothing to interrupt.
    assert manager.windows == [] and len(questions) == 2


def test_time_to_answer_does_not_separate_windows_closed_together(
    manager, busy, questions, tmp_path, monkeypatch
):  # fmt: skip
    first, second = open_window(manager, "first"), open_window(manager, "second")
    work_in(busy, pane(second, "second"))
    monkeypatch.setattr(window_manager, "CLOSED_TOGETHER_S", 0.5)
    questions.answer = YES
    questions.during = lambda: pause(700)
    first.close()
    second.close()
    assert "Quitting interrupts it" in questions[0]  # It was the last window.
    assert len(load_session(tmp_path / "session.json")) == 2


@pytest.mark.parametrize("restart", [False, True])
def test_always_confirming(restart, manager, busy, questions):
    window = open_window(manager, "a")
    dialog = SettingsDialog(window, manager.profiles)
    page = dialog.pages[0]
    assert not page.confirm_restart.isChecked() and not page.confirm_quit.isChecked()
    (page.confirm_restart if restart else page.confirm_quit).setChecked(True)
    dialog.accept()
    page = SettingsDialog(window, manager.profiles).pages[0]
    assert (page.confirm_restart.isChecked(), page.confirm_quit.isChecked()) == (restart, not restart)

    other = open_window(manager, "b")
    manager.quit(restart)
    assert manager.windows == [window, other]
    assert questions[0].startswith("Restart RoomTerm?" if restart else "Quit RoomTerm?")
    other.close()  # Not the last one.
    assert manager.windows == [window] and len(questions) == 1
    work_in(busy, pane(window, "a"))  # That question is the more important one.
    manager.quit(restart)
    assert "working in: a\n" in questions[1]
    busy.clear()

    if restart:
        questions.answer = YES
        manager.quit(restart)
        assert manager.restart_requested and len(questions) == 3
    else:
        window.close()
        assert window.isVisible() and questions[2] == questions[0]
        questions.answer = YES
        window.close()
        assert manager.windows == [] and len(questions) == 4


def test_only_what_is_chosen_is_always_confirmed(manager, questions):
    window = open_window(manager, "a")
    settings.update({settings.CONFIRM_RESTART: True})
    window.close()
    assert manager.windows == [] and questions == []


def test_shutting_down_windows_is_not_held_up(manager, busy, questions):
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    window = open_window(manager, "a")
    work_in(busy, pane(window, "a"))
    settings.update({settings.CONFIRM_QUIT: True})
    assert send(int(window.winId()), WM_QUERYENDSESSION, 0, 0) == 1
    assert send(int(window.winId()), WM_ENDSESSION, 0, 0) == 0  # Another program objected.
    window.close()
    assert window.isVisible() and len(questions) == 1
    send(int(window.winId()), WM_QUERYENDSESSION, 0, 0)
    window.close()
    assert manager.windows == [] and len(questions) == 1


def test_minimized_window_comes_back_as_it_was(manager, busy, questions):
    window = open_window(manager, "a")
    work_in(busy, pane(window, "a"))
    window.showMaximized()
    pause(200)
    window.showMinimized()
    pause(200)
    window.close()
    pause(200)
    assert len(questions) == 1 and window.isMaximized() and not window.isMinimized()
