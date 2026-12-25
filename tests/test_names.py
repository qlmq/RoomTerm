"""Naming tabs and windows, and getting the names back."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QLabel

from roomterm.session_dialog import SessionDialog
from roomterm.session_store import SavedPane, SavedWindow, describe
from common import TAB, actions, focus, pane
from qt_wait import pause


@pytest.fixture
def window(window):
    for _ in range(2):
        window.add_pane(TAB)
    return window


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


def double_click(dock):
    QTest.mouseDClick(dock.tabWidget().findChild(QLabel), Qt.MouseButton.LeftButton)


def test_double_click_renames_a_tab(window, answers):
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


def test_other_ways_to_rename_a_tab(window, answers):
    answers[0].extend(["Logs", "Focused"])
    tab, position = pane(window, 1).tabWidget(), QPoint(5, 5)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position, tab.mapToGlobal(position))
    QApplication.sendEvent(tab, event)
    menu = QApplication.activePopupWidget()
    texts = list(actions(menu))
    assert texts[0] == "Rename tab..." and {"Detach", "Close"} <= set(texts)
    menu.actions()[0].trigger()
    menu.close()
    assert pane(window, 1).windowTitle() == "Logs"

    focus(window, pane(window, 2))
    window._commands["rename_tab"].trigger()
    assert pane(window, 2).windowTitle() == "Focused"


def test_pane_closed_while_naming_it(window, monkeypatch):
    dock = pane(window, 1)

    def get_text(*_, **__):
        dock.closeDockWidget()
        pause(50)
        return "Late", True

    monkeypatch.setattr(QInputDialog, "getText", get_text)
    window.rename_pane(dock)
    assert len(window.terminals()) == 1


def test_name_of_a_window_is_its_title(window, answers):
    entered, offered = answers
    manager, rename = window.manager, window._commands["rename_window"]
    assert rename in window.title_bar._logo.menu().actions()

    def title_after(answer):
        entered.append(answer)
        rename.trigger()
        return window.windowTitle()

    assert title_after(" サーバー ") == "サーバー - RoomTerm"
    assert title_after(None) == "サーバー - RoomTerm"  # Cancelled.
    assert title_after("") == "RoomTerm"
    assert offered == ["", "サーバー", "サーバー"]

    # It goes before that of the session.
    manager.name_window(window, "Work")
    assert window.windowTitle() == "Work - RoomTerm"
    assert title_after("Server") == "Server - RoomTerm" and offered[-1] == ""
    manager.rename_session(window.session, "Play")
    assert window.windowTitle() == "Server - RoomTerm"
    assert title_after("") == "Play - RoomTerm"


def test_names_come_back(window, start):
    manager = window.manager
    manager.open_window()
    for each, name in zip(manager.windows, ("One", "Two")):
        each.name = name
        pane(each, 1).setWindowTitle(f"サーバー {name}")
    manager.quit()

    manager = start(restore=True)
    assert [w.windowTitle() for w in manager.windows] == ["One - RoomTerm", "Two - RoomTerm"]
    dialog = SessionDialog(manager.windows[-1], manager)
    sections = [dialog.tree.topLevelItem(n) for n in range(dialog.tree.topLevelItemCount())]
    opened, _, automatic = ([s.child(n).text(0) for n in range(s.childCount())] for s in sections)
    assert set(opened) == {"One", "Two"} and automatic == ["One, Two"]
    dialog.search.setText("two")
    assert dialog.current().name == "Two"
    dialog.reject()
    (session,) = manager.library.sessions()
    manager.open_session(session)
    names = [(w.name, pane(w, 1).windowTitle()) for w in manager.windows]
    assert names == [("One", "サーバー One"), ("Two", "サーバー Two")] * 2


def test_session_is_described_by_chosen_names():
    def saved(title, cwd=r"C:\Dev\Project"):
        return SavedPane("pane-1", title, "Shell", cwd)

    panes = [saved("Shell (2)"), saved("Logs"), saved("Shell", None)]
    unnamed = SavedWindow(b"", b"", panes)
    assert describe([unnamed]) == "Project, Logs, Shell"
    work = SavedWindow(b"", b"", panes, name="Work")
    assert describe([work, unnamed]) == "Work, Project, Logs, ..."
