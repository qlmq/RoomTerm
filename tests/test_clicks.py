"""Clicks on tabs and beside them, and reopening closed tabs."""

from uuid import uuid4

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from roomterm import clicks, settings
from roomterm.claude_sessions import ClaudeSession
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.settings_dialog import SettingsDialog
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

ONE = ShellProfile("One", ["cmd.exe"])
TWO = ShellProfile("Two", ["cmd.exe"])


@pytest.fixture
def window(tmp_path):
    manager = WindowManager(ProfileSet([ONE, TWO], ONE), tmp_path / "session.json")
    window = manager.create_window()
    window.resize(1000, 500)
    window.show()
    yield window
    manager.quit()
    pause(300)


def docks(window):
    return list(window.dock_manager.dockWidgetsMap().values())


def newest(window):
    return max(docks(window), key=lambda dock: int(dock.objectName().split("-")[1]))


def activate(window, dock):
    dock.setAsCurrentTab()
    window._activate_pane(dock)
    assert wait_until(lambda: window.focused_pane() is dock)


def click_bar(dock, button, double=False):
    """Click right of the tabs."""
    bar = dock.dockAreaWidget().titleBar()
    tabs = [d.tabWidget() for d in dock.dockAreaWidget().dockWidgets()]
    right = max(tab.mapTo(bar, QPoint(tab.width(), 0)).x() for tab in tabs)
    target = bar.childAt(right + 40, bar.height() // 2)
    (QTest.mouseDClick if double else QTest.mouseClick)(target, button)
    pause(100)


def double_click_bar(dock):
    click_bar(dock, Qt.MouseButton.LeftButton, double=True)


def middle_click_bar(dock):
    click_bar(dock, Qt.MouseButton.MiddleButton)


def test_double_click_adds_a_tab_to_that_bar(window):
    left = window.add_pane(ads.CenterDockWidgetArea, ONE)
    right = window.add_pane(ads.RightDockWidgetArea, TWO)
    pause(200)
    for dock in (left, right):
        double_click_bar(dock)
        new = newest(window)
        assert new.dockAreaWidget() is dock.dockAreaWidget()
        assert new.widget().profile is dock.widget().profile
        assert not dock.isFloating() and not new.isFloating()
    assert len(docks(window)) == 4


def test_new_tabs_may_use_the_default_shell(window):
    dialog = SettingsDialog(window, window.manager.profiles)
    page = dialog.pages[3]
    assert page.new_tab.currentData() is False
    page.new_tab.setCurrentIndex(1)
    dialog.accept()
    assert SettingsDialog(window, window.manager.profiles).pages[3].new_tab.currentIndex() == 1

    first = window.add_pane(ads.CenterDockWidgetArea, TWO)
    pause(200)
    double_click_bar(first)
    assert newest(window).widget().profile is ONE
    activate(window, first)
    window._commands["new_tab"].trigger()
    assert newest(window).widget().profile is ONE
    activate(window, first)
    window._commands["split_right"].trigger()  # Splits stay with the current shell.
    assert newest(window).widget().profile is TWO


def test_middle_click_reopens_the_tabs_closed_last(window, tmp_path):
    folder = tmp_path / "some folder"
    folder.mkdir()
    keep = window.add_pane(ads.CenterDockWidgetArea, ONE)
    named = window.add_pane(ads.CenterDockWidgetArea, TWO)
    named.setWindowTitle("server")
    other = window.add_pane(ads.CenterDockWidgetArea, ONE)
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
    assert [d.windowTitle() for d in docks(window)] == ["One", "One (2)"]
    middle_click_bar(keep)
    reopened = next(d for d in docks(window) if d.windowTitle() == "server")
    assert reopened.widget().profile is TWO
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
    pause(100)


def test_middle_click_closes_a_tab_in_the_background(window):
    first, second, third = (window.add_pane(ads.CenterDockWidgetArea) for _ in range(3))
    click_tab(second)
    assert docks(window) == [first, third] and third.isCurrentTab()
    middle_click_bar(first)
    assert len(docks(window)) == 3


def choose(window, **actions):
    """As in the settings."""
    dialog = SettingsDialog(window, window.manager.profiles)
    boxes = dialog.pages[5].actions
    for click, action in actions.items():
        boxes[click].setCurrentIndex(boxes[click].findData(action))
    dialog.accept()
    window.manager.apply_settings()


def test_actions_of_the_clicks_can_be_chosen(window, monkeypatch):
    renamed = []
    monkeypatch.setattr(type(window), "rename_pane", lambda self, dock: renamed.append(dock))
    first, second = (window.add_pane(ads.CenterDockWidgetArea) for _ in range(2))
    click_tab(first, double=True)
    assert renamed == [first]

    choose(window, tab_double="none", tab_middle="rename", bar_double="none", bar_middle="new_tab")
    assert settings.get("clicks", {}) == {
        "tab_double": "none", "tab_middle": "rename", "bar_double": "none", "bar_middle": "new_tab",
    }  # fmt: skip
    click_tab(first, double=True)
    double_click_bar(first)
    assert len(docks(window)) == 2 and len(renamed) == 1
    assert not first.dockAreaWidget().dockContainer().isFloating()  # As the library would.
    click_tab(first)
    assert renamed == [first, first]
    middle_click_bar(first)
    assert len(docks(window)) == 3

    choose(window, tab_double="close", tab_middle="detach")
    choose(window, bar_double="reopen", bar_middle="detach_all")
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

    choose(window, **{click.id: click.default for click in clicks.clicks()})
    assert settings.get("clicks", {"x": "y"}) == {}


def test_unknown_actions_in_the_settings_are_ignored():
    settings.update({"clicks": {"tab_double": "explode", "tab_middle": "new_tab", "bar_double": 3}})
    assert clicks.load() == {click.id: click.default for click in clicks.clicks()}
    assert set(clicks.action_texts()) == {a for click in clicks.clicks() for a in click.actions}


def test_window_without_panes(window):
    window.add_pane(ads.CenterDockWidgetArea, TWO).closeDockWidget()
    pause(200)
    empty = window.dock_manager
    assert window.childAt(empty.mapTo(window, empty.rect().center())) is empty
    for button, click, profile in (
        (Qt.MouseButton.MiddleButton, QTest.mouseClick, TWO),
        (Qt.MouseButton.LeftButton, QTest.mouseDClick, ONE),
    ):
        click(empty, button)
        pause(200)
        (dock,) = docks(window)
        assert dock.widget().profile is profile
        dock.closeDockWidget()
        pause(200)


def test_detached_and_restored_tab_bars(window):
    window.add_pane(ads.CenterDockWidgetArea)
    detached = window.add_pane(ads.RightDockWidgetArea)
    detached.setFloating()
    pause(200)
    # With a single tab, a detached window has no tab bar.
    window.add_pane(ads.CenterDockWidgetArea, beside=detached.dockAreaWidget())
    state, = window.manager.states()
    again = window.manager._reopen(state)
    pause(300)
    for number in (1, 2):
        dock = again.dock_manager.findDockWidget(f"pane-{number}")
        double_click_bar(dock)
        assert newest(again).dockAreaWidget() is dock.dockAreaWidget()
        newest(again).closeDockWidget()
        middle_click_bar(dock)
        assert newest(again).dockAreaWidget() is dock.dockAreaWidget()
    assert len(docks(again)) == 5


def test_conversation_is_resumed_unless_it_runs_already(window, monkeypatch):
    command = f"claude --resume {uuid4()}"
    session = ClaudeSession("C:\\", command, False)
    keep = window.add_pane(ads.CenterDockWidgetArea)
    dock = window.add_pane(ads.CenterDockWidgetArea)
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
        dock = window.add_pane(ads.CenterDockWidgetArea)
        dock.setWindowTitle(name)
        dock.closeDockWidget()
    assert [pane.title for pane in window._closed_panes] == ["b", "c"]
