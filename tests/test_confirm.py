"""The questions before closing panes and windows, restarting and quitting."""

import ctypes
from ctypes import wintypes

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QLabel, QMessageBox

from roomterm import settings, window_manager
from roomterm.claude_sessions import ClaudeSession
from roomterm.main_window import WM_ENDSESSION, WM_QUERYENDSESSION
from roomterm.session_store import load_session
from roomterm.settings_dialog import SettingsDialog
from common import TAB, actions, pane, titles
from qt_wait import pause, wait_until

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
def manager(start, busy, questions):
    return start()


def open_window(manager, *names):
    """A window with tabs of these names."""
    window, area = manager.create_window(), None
    for name in names:
        dock = window.add_pane(TAB, beside=area)
        dock.setWindowTitle(name)
        area = dock.dockAreaWidget()
    window.show()
    assert wait_until(lambda: len(window.shells()) == len(names))
    return window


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
    actions(window._create_tab_menu(dock.tabWidget()))[text].trigger()


def test_closing_a_pane_asks_if_claude_is_working_in_it(manager, busy, questions):
    ways = click_close_button, middle_click, use_shortcut, use_menu
    window = open_window(manager, "idle", *(close.__name__ for close in ways))
    for close in ways:
        name, count = close.__name__, len(titles(window))
        work_in(busy, pane(window, name))
        for questions.answer, left in ((NO, count), (YES, count - 1)):
            questions.clear()
            close(window, pane(window, name))
            pause(20)
            (question,) = questions
            assert question.startswith(f"Claude Code is still working in: {name}\n")
            assert len(titles(window)) == left, name
    questions.clear()
    middle_click(window, pane(window, "idle"))
    pause(20)
    assert titles(window) == [] and questions == []


def test_panes_closed_together_are_confirmed_together(manager, busy, questions):
    window = open_window(manager, "a", "b", "c", "d")
    work_in(busy, pane(window, "b"), pane(window, "c"))
    use_menu(window, pane(window, "a"), "Close Others")
    pause(20)
    assert len(questions) == 1 and "b" in questions[0].split("\n")[0] and len(titles(window)) == 4

    for name in ("c", "d"):  # A detached window with two tabs.
        pane(window, name).setFloating()
    window.dock_manager.addDockWidgetTabToArea(
        pane(window, "d"), pane(window, "c").dockAreaWidget()
    )
    pause(50)
    detached = pane(window, "c").dockAreaWidget().window()
    assert detached is pane(window, "d").dockAreaWidget().window() and detached is not window
    detached.close()
    pause(20)
    assert len(questions) == 2 and "working in: c\n" in questions[1]
    assert len(titles(window)) == 4 and detached.isVisible()
    questions.answer = YES
    detached.close()
    pause(50)
    assert titles(window) == ["a", "b"]
    use_menu(window, pane(window, "a"), "Close Others")
    pause(20)
    assert titles(window) == ["a"] and len(questions) == 4


def test_shell_may_end_while_being_asked(manager, busy, questions):
    window = open_window(manager, "a", "b")
    work_in(busy, pane(window, "b"))
    questions.answer = YES
    questions.during = lambda: (pane(window, "b").widget().finished.emit(0), pause(20))
    middle_click(window, pane(window, "b"))
    pause(20)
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
    monkeypatch.setattr(window_manager, "CLOSED_TOGETHER_S", 0.3)
    questions.answer = YES
    questions.during = lambda: pause(400)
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
    chosen = page.confirm_restart.isChecked(), page.confirm_quit.isChecked()
    assert chosen == (restart, not restart)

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
        manager.quit(restart)  # Without windows, there is nothing to ask about.
        assert len(questions) == 3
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


@pytest.mark.parametrize("only_several", [False, True])
def test_always_confirming_to_close_a_window(only_several, manager, busy, questions):
    window = open_window(manager, "a")
    dialog = SettingsDialog(window, manager.profiles)
    page = dialog.pages[0]
    assert not page.confirm_close.isChecked() and not page.only_several.isEnabled()
    page.confirm_close.click()
    assert page.only_several.isEnabled() and not page.only_several.isChecked()
    assert page.also_detached.isEnabled() and not page.also_detached.isChecked()
    page.also_detached.setChecked(only_several)
    page.only_several.setChecked(only_several)
    dialog.accept()
    page = SettingsDialog(window, manager.profiles).pages[0]
    assert page.confirm_close.isChecked() and page.only_several.isEnabled()
    assert page.only_several.isChecked() == page.also_detached.isChecked() == only_several

    one, two, empty = (open_window(manager, *names) for names in (["b"], ["c", "d"], []))
    empty.close()  # Nothing would be lost.
    assert questions == [] and empty not in manager.windows
    one.close()
    assert (one in manager.windows) != only_several and len(questions) == (not only_several)
    questions.clear()
    pane(two, "d").setFloating()  # Still one of its panes.
    two.close()
    assert two in manager.windows and questions[0].startswith("Close this window?")
    work_in(busy, pane(two, "c"))  # That question is the more important one.
    two.close()
    assert "working in: c\n" in questions[1] and len(questions) == 2
    busy.clear()
    questions.answer = YES
    two.close()
    assert two not in manager.windows and len(questions) == 3


def detach(window, *names):
    """Put these panes into a detached window of their own."""
    first, *others = (pane(window, name) for name in names)
    first.setFloating()
    for dock in others:
        window.dock_manager.addDockWidgetTabToArea(dock, first.dockAreaWidget())
    pause(50)
    return first.floatingDockContainer()


@pytest.mark.parametrize("only_several", [False, True])
def test_always_confirming_to_close_a_detached_window(only_several, manager, busy, questions):
    settings.update({
        settings.CONFIRM_CLOSE: True, settings.CONFIRM_CLOSE_DETACHED: True,
        settings.CONFIRM_CLOSE_ONLY_SEVERAL: only_several,
    })  # fmt: skip
    window = open_window(manager, *"abcdefg")
    one, two = detach(window, "b"), detach(window, "c", "d")
    two.close()
    pause(20)
    assert questions == ["Close the detached window with these panes: c, d?\n"
                         "This ends their programs."]  # fmt: skip
    assert two.isVisible() and len(titles(window)) == 7
    questions.clear()
    one.close()
    pause(20)
    assert len(questions) == (not only_several) and ("b" in titles(window)) != only_several
    questions.clear()

    work_in(busy, pane(window, "d"))  # That question is the more important one.
    two.close()
    pause(20)
    assert "working in: d\n" in questions.pop() and questions == []
    busy.clear()
    # Closing tabs is not closing the window, even if none is left in it.
    middle_click(window, pane(window, "c"))
    pause(20)
    middle_click(window, pane(window, "d"))
    use_menu(window, pane(window, "f"), "Close Others")
    pause(20)
    assert questions == [] and not {"a", "c", "d", "e", "g"} & {*titles(window)}

    questions.answer = YES
    window.add_pane(TAB).setWindowTitle("h")
    last = detach(window, "f", "h")
    last.close()
    pause(50)
    assert len(questions) == 1 and not {"f", "h"} & {*titles(window)}


def test_detached_windows_are_confirmed_only_if_chosen(manager, questions):
    window = open_window(manager, "a", "b", "c", "d")
    detached = detach(window, "a", "b")
    settings.update({settings.CONFIRM_CLOSE: True})
    detached.close()
    pause(50)
    assert questions == [] and titles(window) == ["c", "d"]
    settings.update({settings.CONFIRM_CLOSE: False, settings.CONFIRM_CLOSE_DETACHED: True})
    detach(window, "c", "d").close()
    pause(50)
    assert questions == [] and titles(window) == []


@pytest.mark.parametrize("confirms_quit", [False, True])
def test_last_window_is_confirmed_once(confirms_quit, manager, questions):
    settings.update({
        settings.CONFIRM_CLOSE: True, settings.CONFIRM_CLOSE_ONLY_SEVERAL: True,
        settings.CONFIRM_QUIT: confirms_quit,
    })  # fmt: skip
    window = open_window(manager, "a", "b")
    window.close()
    assert window.isVisible() and len(questions) == 1
    assert questions[0].startswith("Quit RoomTerm?")
    window._close_pane(pane(window, "b"))
    window.close()  # With one pane, only quitting may need the question.
    assert (window in manager.windows) == confirms_quit and len(questions) == 1 + confirms_quit


def test_quitting_from_the_menu_is_not_closing_a_window(manager, questions):
    settings.update({settings.CONFIRM_CLOSE: True})
    open_window(manager, "a"), open_window(manager, "b")
    manager.quit()
    assert manager.windows == [] and questions == []


def test_shutting_down_windows_is_not_held_up(manager, busy, questions):
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    window = open_window(manager, "a")
    work_in(busy, pane(window, "a"))
    settings.update({settings.CONFIRM_QUIT: True, settings.CONFIRM_CLOSE: True})
    assert send(int(window.winId()), WM_QUERYENDSESSION, 0, 0) == 1
    assert send(int(window.winId()), WM_ENDSESSION, 0, 0) == 0  # Another program objected.
    window.close()
    assert window.isVisible() and len(questions) == 1
    send(int(window.winId()), WM_QUERYENDSESSION, 0, 0)
    window.close()
    assert manager.windows == [] and len(questions) == 1
    send(int(window.winId()), WM_ENDSESSION, 0, 0)  # For Qt, which would go on expecting it.


def test_minimized_window_comes_back_as_it_was(manager, busy, questions):
    window = open_window(manager, "a")
    work_in(busy, pane(window, "a"))
    window.showMaximized()
    pause(50)
    window.showMinimized()
    pause(50)
    window.close()
    pause(50)
    assert len(questions) == 1 and window.isMaximized() and not window.isMinimized()
