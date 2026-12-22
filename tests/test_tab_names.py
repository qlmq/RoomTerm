"""Renaming tabs, and getting the names back."""

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QLabel, QMenu

from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.session_dialog import _summary
from roomterm.session_store import SavedPane, SavedWindow
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["cmd.exe"])
PROFILES = ProfileSet([SHELL], SHELL)


@pytest.fixture
def window(tmp_path):
    window = WindowManager(PROFILES, tmp_path / "session.json").create_window()
    for _ in range(2):
        window.add_pane(ads.CenterDockWidgetArea)
    window.show()
    pause(200)
    yield window
    window.manager.quit()
    pause(300)


@pytest.fixture
def answers(monkeypatch):
    """What to enter in the dialog, in turn; None cancels. Collects what it offered."""
    answers, offered = [], []

    def get_text(*_, text):
        offered.append(text)
        answer = answers.pop(0)
        return (answer or "", answer is not None)

    monkeypatch.setattr(QInputDialog, "getText", get_text)
    return answers, offered


def pane(window, number):
    return window.dock_manager.dockWidgetsMap()[f"pane-{number}"]


def double_click(dock):
    QTest.mouseDClick(dock.tabWidget().findChild(QLabel), Qt.MouseButton.LeftButton)


def test_double_click_renames(window, answers):
    entered, offered = answers
    first, second = pane(window, 1), pane(window, 2)
    entered += [" サーバー ", None, "", "Shell"]
    double_click(first)
    assert first.windowTitle() == first.tabWidget().text() == "サーバー"
    assert not first.isFloating()
    double_click(first)  # Cancelled.
    assert first.windowTitle() == "サーバー"
    double_click(second)  # Empty: the automatic name, whose first one is free now.
    assert second.windowTitle() == "Shell"
    double_click(first)  # Tabs may have the same name.
    assert first.windowTitle() == "Shell"
    assert offered == ["Shell", "サーバー", "Shell (2)", "サーバー"]


def test_context_menu_renames(window, answers):
    answers[0].append("Logs")
    dock = pane(window, 1)
    tab = dock.tabWidget()
    position = QPoint(5, 5)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position, tab.mapToGlobal(position))
    QApplication.sendEvent(tab, event)
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    texts = [action.text() for action in menu.actions()]
    assert texts[0] == "Rename tab..." and {"Detach", "Close"} <= set(texts)
    menu.actions()[0].trigger()
    menu.close()
    assert dock.windowTitle() == "Logs"


def test_command_renames_the_focused_pane(window, answers):
    answers[0].append("Focused")
    window._activate_pane(pane(window, 2))
    assert wait_until(lambda: window.focused_pane() is pane(window, 2))
    window._commands["rename_tab"].trigger()
    assert pane(window, 2).windowTitle() == "Focused"


def test_pane_closed_while_naming_it(window, monkeypatch):
    dock = pane(window, 1)

    def get_text(*_, **__):
        dock.closeDockWidget()
        pause(200)
        return "Late", True

    monkeypatch.setattr(QInputDialog, "getText", get_text)
    window.rename_pane(dock)
    assert len(window.terminals()) == 1


def test_names_come_back(window, answers, tmp_path):
    answers[0].append("サーバー")
    double_click(pane(window, 1))
    manager = window.manager
    manager.name_window(window, "Work")
    session = manager.library.sessions()[0]
    manager.quit()
    pause(300)

    manager = WindowManager(PROFILES, tmp_path / "session.json")
    assert manager.restore()
    assert pane(manager.windows[0], 1).windowTitle() == "サーバー"
    manager.open_window()
    manager.windows[0].close()
    manager.open_session(session)
    assert pane(manager.windows[-1], 1).windowTitle() == "サーバー"
    manager.quit()
    pause(300)


def test_session_is_described_by_chosen_names():
    def saved(title, cwd=r"C:\Dev\Project"):
        return SavedPane("pane-1", title, "Shell", cwd)

    panes = [saved("Shell (2)"), saved("Logs"), saved("Shell", None)]
    unnamed = SavedWindow(b"", b"", panes)
    assert _summary([unnamed]) == "Project, Logs, Shell"
    assert _summary([SavedWindow(b"", b"", panes, name="Work"), unnamed]) == "Work, Project, Logs, ..."
