"""Clicks on tabs and beside them, and reopening closed tabs."""

from uuid import uuid4

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from roomterm import clicks, settings
from roomterm.claude_sessions import ClaudeSession
from roomterm.settings_dialog import SettingsDialog
from common import OTHER, RIGHT, SHELL, TAB, docks, pane, titles
from qt_wait import pause, wait_until


def newest(window):
    return max(docks(window), key=lambda dock: int(dock.objectName().split("-")[1]))


def click_bar(dock, button, double=False):
    """Click right of the tabs."""
    bar = dock.dockAreaWidget().titleBar()
    tabs = [d.tabWidget() for d in dock.dockAreaWidget().dockWidgets()]
    right = max(tab.mapTo(bar, QPoint(tab.width(), 0)).x() for tab in tabs)
    target = bar.childAt(right + 40, bar.height() // 2)
    (QTest.mouseDClick if double else QTest.mouseClick)(target, button)
    pause(20)


def double_click_bar(dock):
    click_bar(dock, Qt.MouseButton.LeftButton, double=True)


def middle_click_bar(dock):
    click_bar(dock, Qt.MouseButton.MiddleButton)


def test_double_click_adds_a_tab_to_that_bar(window):
    left = window.add_pane(TAB, SHELL)
    right = window.add_pane(RIGHT, OTHER)
    pause(20)
    for dock in (left, right):
        double_click_bar(dock)
        new = newest(window)
        assert new.dockAreaWidget() is dock.dockAreaWidget()
        assert new.widget().profile is dock.widget().profile
        assert not dock.isFloating() and not new.isFloating()
    assert len(docks(window)) == 4


def test_middle_click_reopens_the_tabs_closed_last(window, tmp_path):
    folder = tmp_path / "some folder"
    folder.mkdir()
    keep = window.add_pane(TAB, SHELL)
    named = window.add_pane(TAB, OTHER)
    named.setWindowTitle("server")
    other = window.add_pane(TAB, SHELL)
    assert wait_until(lambda: named.widget().cwd)
    named.widget().session.write(f'cd /d "{folder}"\r')
    assert wait_until(lambda: named.widget().cwd == str(folder))
    sessions = [named.widget().session, other.widget().session]
    middle_click_bar(keep)  # Nothing was closed yet.
    assert len(docks(window)) == 3

    named.closeDockWidget()
    other.closeDockWidget()
    assert all(session._closed for session in sessions)
    middle_click_bar(keep)
    assert titles(window) == ["Shell", "Shell (2)"]
    middle_click_bar(keep)
    reopened = pane(window, "server")
    assert reopened.widget().profile is OTHER
    assert reopened.dockAreaWidget() is keep.dockAreaWidget()
    assert wait_until(lambda: f"{folder}>" in reopened.widget().terminal.text().replace("\n", ""))
    middle_click_bar(keep)
    assert len(docks(window)) == 3


def click_tab(dock, double=False):
    label = dock.tabWidget().findChild(QLabel)
    if double:
        QTest.mouseDClick(label, Qt.MouseButton.LeftButton)
    else:
        QTest.mouseClick(label, Qt.MouseButton.MiddleButton)
    pause(20)


def test_middle_click_closes_a_tab_in_the_background(window):
    first, second, third = (window.add_pane(TAB) for _ in range(3))
    click_tab(second)
    assert docks(window) == [first, third] and third.isCurrentTab()
    middle_click_bar(first)
    assert len(docks(window)) == 3


def choose(window, **actions):
    settings.update({clicks.SETTING: actions})
    window.manager.apply_settings()


def test_actions_of_the_clicks_can_be_chosen(window, monkeypatch):
    renamed = []
    monkeypatch.setattr(type(window), "rename_pane", lambda self, dock: renamed.append(dock))
    first, second = (window.add_pane(TAB) for _ in range(2))
    click_tab(first, double=True)
    assert renamed == [first]

    dialog = SettingsDialog(window, window.manager.profiles)
    boxes = dialog.pages[5].actions
    chosen = {
        "tab_double": "none", "tab_middle": "rename", "bar_double": "none", "bar_middle": "new_tab",
    }  # fmt: skip
    for click, action in chosen.items():
        boxes[click].setCurrentIndex(boxes[click].findData(action))
    dialog.accept()
    window.manager.apply_settings()
    assert settings.get(clicks.SETTING, {}) == chosen
    click_tab(first, double=True)
    double_click_bar(first)
    assert len(docks(window)) == 2 and len(renamed) == 1
    assert not first.dockAreaWidget().dockContainer().isFloating()  # As the library would.
    click_tab(first)
    assert renamed == [first, first]
    middle_click_bar(first)
    assert len(docks(window)) == 3

    choose(
        window, tab_double="close", tab_middle="detach", bar_double="reopen", bar_middle="detach_all"
    )  # fmt: skip
    third = newest(window)
    click_tab(third, double=True)
    assert docks(window) == [first, second]
    double_click_bar(first)
    assert len(docks(window)) == 3
    click_tab(second)
    assert second.isFloating() and not first.isFloating()
    middle_click_bar(first)
    assert first.dockAreaWidget().dockContainer().isFloating()
    assert len(first.dockAreaWidget().dockWidgets()) == 2


def test_unknown_actions_in_the_settings_are_ignored():
    settings.update({"clicks": {"tab_double": "explode", "tab_middle": "new_tab", "bar_double": 3}})
    defaults = {click.id: click.default for click in clicks.clicks()}
    assert clicks.load() == defaults and clicks.to_settings(defaults) == {clicks.SETTING: {}}
    assert set(clicks.action_texts()) == {a for click in clicks.clicks() for a in click.actions}


def test_window_without_panes(window):
    window.add_pane(TAB, OTHER).closeDockWidget()
    pause(20)
    empty = window.dock_manager
    assert window.childAt(empty.mapTo(window, empty.rect().center())) is empty
    for button, click, profile in (
        (Qt.MouseButton.MiddleButton, QTest.mouseClick, OTHER),
        (Qt.MouseButton.LeftButton, QTest.mouseDClick, SHELL),
    ):
        click(empty, button)
        pause(20)
        (dock,) = docks(window)
        assert dock.widget().profile is profile
        dock.closeDockWidget()
        pause(20)


def test_detached_and_restored_tab_bars(window):
    window.add_pane(TAB)
    detached = window.add_pane(RIGHT)
    detached.setFloating()
    pause(20)
    # With a single tab, a detached window has no tab bar.
    window.add_pane(TAB, beside=detached.dockAreaWidget())
    state, = window.manager.states()
    again = window.manager._reopen(state)
    pause(50)
    for number in (1, 2):
        dock = pane(again, number)
        double_click_bar(dock)
        assert newest(again).dockAreaWidget() is dock.dockAreaWidget()
        newest(again).closeDockWidget()
        middle_click_bar(dock)
        assert newest(again).dockAreaWidget() is dock.dockAreaWidget()
    assert len(docks(again)) == 5


def test_conversation_is_resumed_unless_it_runs_already(window, monkeypatch):
    command = f"claude --resume {uuid4()}"
    session = ClaudeSession("C:\\", command, False)
    keep = window.add_pane(TAB)
    dock = window.add_pane(TAB)
    assert wait_until(lambda: len(window.shells()) == 2)
    pid = dock.widget().session.pid
    monkeypatch.setattr(
        "roomterm.main_window.find_sessions", lambda pids: {p: session for p in pids if p == pid}
    )
    typed = []
    monkeypatch.setattr(
        "roomterm.terminal_widget.TerminalWidget.run",
        lambda self, profile, cwd, command, run=type(keep.widget()).run: (
            typed.append((cwd, command)), run(self, profile, cwd, None),
        ),
    )  # fmt: skip
    dock.closeDockWidget()
    closed = list(window._closed_panes)
    window._commands["reopen_pane"].trigger()
    assert typed == [("C:\\", command)]

    window._closed_panes = closed
    monkeypatch.setattr(window.manager, "running_conversations", lambda: {command})
    window._commands["reopen_pane"].trigger()
    assert typed[1:] == [("C:\\", None)]


def test_only_some_closed_tabs_are_kept(window, monkeypatch):
    monkeypatch.setattr("roomterm.main_window.MAX_CLOSED_PANES", 2)
    for name in ("a", "b", "c"):
        dock = window.add_pane(TAB)
        dock.setWindowTitle(name)
        dock.closeDockWidget()
    assert [pane.title for pane in window._closed_panes] == ["b", "c"]
