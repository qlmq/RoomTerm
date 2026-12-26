"""Which buttons the toolbar has, what they do, and choosing them in the settings."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from roomterm import elevation, settings, theme, toolbar
from roomterm.settings_dialog import SettingsDialog
from roomterm.shortcuts import commands
from common import (
    OTHER, PROFILES, RIGHT, SHELL, TAB, actions, docks, focus, group, in_dialog, pane,
    toolbar_items,
)  # fmt: skip
from qt_wait import pause, wait_until

DEFAULT = [
    "shell:Shell", "shell:Other", "separator", "split_right", "split_down", "space",
    "color_scheme", "settings",
]  # fmt: skip


def saved():
    return settings.get(toolbar.SETTING, [])


def show(window, *buttons):
    window.manager.show_toolbar(list(buttons))
    pause(0)


def click(window, name):
    QTest.mouseClick(toolbar_items(window)[name], Qt.MouseButton.LeftButton)


def drop(source, button, target, row=None):
    """What a list gets when a button is dropped before the row, or below all of them."""
    names = [source.item(n).text() for n in range(source.count())]
    source.setCurrentRow(names.index(button))
    rect = target.visualItemRect(target.item(target.count() - 1 if row is None else row))
    y = rect.bottom() + 5 if row is None else rect.top() + 2
    target.dropEvent(SimpleNamespace(
        source=lambda: source, position=lambda: QPointF(20, y),
        setDropAction=lambda action: None, accept=lambda: None,
    ))  # fmt: skip


@pytest.fixture
def page(window):
    """The page of a dialog that is tried on the window."""
    dialog = SettingsDialog(window, window.manager.profiles)
    dialog.toolbar_chosen.connect(window.manager.show_toolbar)
    dialog.show_toolbar_page()
    dialog.show()
    pause(20)
    return dialog._toolbar


def test_buttons_without_a_choice():
    assert toolbar.load(PROFILES) == toolbar.default(PROFILES) == DEFAULT
    # From before the other buttons could be chosen.
    settings.update({settings.SHELL_ORDER: ["Gone", "Other"], settings.HIDDEN_SHELLS: ["Gone"]})
    assert toolbar.load(PROFILES) == ["shell:Other", "shell:Shell", *DEFAULT[2:]]


def test_shells_that_come_and_go():
    settings.update({toolbar.SETTING: ["quit", "shell:Gone", "settings"]})
    chosen = toolbar.load(PROFILES)  # New ones are shown.
    assert chosen == ["quit", "shell:Gone", "shell:Shell", "shell:Other", "settings"]
    chosen.remove("shell:Other")
    settings.update({settings.HIDDEN_SHELLS: ["Hidden and gone"]})
    settings.update(toolbar.to_settings(chosen, PROFILES))
    assert toolbar.load(PROFILES) == saved() == chosen
    assert settings.get(settings.HIDDEN_SHELLS, []) == ["Other", "Hidden and gone"]


def test_every_command_can_be_a_button(window):
    names = [command.id for command in commands()]
    show(window, *names)
    items = toolbar_items(window)
    assert list(items) == [*(c.text for c in commands()), "space"]  # To drag the window by.
    assert not any(button.icon().isNull() for name, button in items.items() if name != "space")
    for name in toolbar.GAPS:
        assert not theme.icon(toolbar.icon_name(name)).isNull()


def test_unknown_buttons_are_left_out(window):
    show(window, "from_the_future", "shell:Gone", "space", "quit")
    assert list(toolbar_items(window)) == ["space", "Quit RoomTerm"]


def test_buttons_without_room_are_in_a_menu(window):
    bar = window.title_bar.toolbar
    show(window, "shell:Shell", "shell:Other", "separator", "split_right", "space", "settings")
    window.resize(900, 300)
    pause(20)
    assert bar.more.isHidden()

    def seen(width):
        window.resize(width, 300)
        pause(20)
        shown = [item for item in (*bar.items, bar.more) if not item.isHidden()]
        areas = sorted((item.geometry() for item in shown), key=lambda area: area.left())
        assert all(a.right() < b.left() for a, b in zip(areas, areas[1:]))
        assert areas[-1].right() < bar.width() and bar.geometry().right() < window.width()
        return [name for name, item in toolbar_items(window).items() if item in shown]

    fixed = window.width() - bar.width()
    needed = sum(item.minimumWidth() + 2 for item in bar.items) - 2
    assert seen(fixed + needed) == list(toolbar_items(window)) and bar.more.isHidden()
    assert seen(fixed + needed - 1) == ["Shell", "Other", "space", "Settings"]
    assert seen(fixed + 130) == ["space", "Settings"]
    menu = bar.more.menu()
    menu.aboutToShow.emit()
    assert [action.text() for action in menu.actions()] == ["Shell", "Other", "", "Split right"]
    actions(menu)["Other"].trigger()
    assert [terminal.profile for terminal in window.terminals()] == [OTHER]
    actions(menu)["Split right"].trigger()
    assert len(window.terminals()) == 2
    assert len(seen(900)) == 6 and bar.more.isHidden()


def test_buttons_for_tabs(window):
    show(window, "close_others", "detach_tab", "move_tab")
    for name in ("Close other tabs", "Detach tab", "Move tab to another window..."):
        click(window, name)  # Nothing to do without a pane.
    for area in (TAB, TAB, TAB, RIGHT):
        window.add_pane(area)
    kept = pane(window, 2)
    focus(window, kept)
    click(window, "Close other tabs")
    assert wait_until(lambda: docks(window) == [kept, pane(window, 4)])

    click(window, "Move tab to another window...")
    menu = QApplication.activePopupWidget()
    assert "New window" in actions(menu)
    menu.close()
    window.add_pane(TAB)
    focus(window, kept)
    click(window, "Detach tab")
    assert wait_until(kept.isFloating)
    focus(window, kept)
    click(window, "Detach tab")  # It is already.
    assert kept.isFloating() and len(docks(window)) == 3


def test_buttons_and_menu_for_groups_of_tabs(window):
    show(window, "close_group", "close_other_groups", "detach_group")
    for name in ("Close group", "Close other groups", "Detach group"):
        click(window, name)  # Nothing to do without a pane.
    for area in (TAB, TAB, RIGHT, RIGHT, RIGHT):
        window.add_pane(area)
    first = [pane(window, 1), pane(window, 2)]
    focus(window, first[0])
    click(window, "Detach group")
    assert wait_until(first[0].isInFloatingContainer)
    assert group(first[0]) == first
    focus(window, pane(window, 3))
    click(window, "Close group")
    assert wait_until(lambda: docks(window) == [*first, pane(window, 4), pane(window, 5)])

    bar = pane(window, 4).dockAreaWidget().titleBar()
    at = QPoint(bar.width() - 40, 10)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at, bar.mapToGlobal(at))
    QApplication.sendEvent(bar, event)
    menu = QApplication.activePopupWidget()
    assert list(actions(menu)) == [
        "Tab position", "", "Detach group", "Close group", "Close other groups",
    ]  # fmt: skip
    actions(menu)["Close other groups"].trigger()  # Not the detached one.
    menu.close()
    assert wait_until(lambda: docks(window) == [*first, pane(window, 4)])
    focus(window, first[1])
    click(window, "Close other groups")
    pause(20)
    assert len(docks(window)) == 3
    assert "Close other groups" not in actions(window._create_bar_menu(first[1].dockAreaWidget()))


def test_menu_of_a_button(window):
    show(window, "shell:Other", "quit", "space")
    button = toolbar_items(window)["Quit RoomTerm"]
    button.customContextMenuRequested.emit(QPoint(5, 5))
    menu = QApplication.activePopupWidget()
    actions(menu)["Hide from the toolbar"].trigger()
    menu.close()
    assert list(toolbar_items(window)) == ["Other", "space"]
    actions(window._create_shell_menu(OTHER))["Hide from the toolbar"].trigger()
    assert list(toolbar_items(window)) == ["space"] == saved()
    assert settings.get(settings.HIDDEN_SHELLS, []) == ["Shell", "Other"]

    titles = []
    in_dialog(lambda dialog: (titles.append(dialog.sidebar.currentItem().text()), dialog.reject()))
    actions(window._create_shell_menu(SHELL))["Customize the toolbar..."].trigger()
    assert titles == ["Toolbar"]


def test_dragging_in_the_settings(window, page):
    assert page.buttons() == DEFAULT
    drop(page.shown, "Settings", page.shown, 0)
    drop(page.shown, "Shell", page.shown, 3)
    drop(page.others, "New tab", page.shown, 1)
    drop(page.others, "Separator", page.shown)
    drop(page.shown, "Split down", page.others, 0)
    drop(page.others, "Quit RoomTerm", page.others, 0)  # Has no order of its own.
    expected = [
        "settings", "new_tab", "shell:Other", "shell:Shell", "separator", "split_right", "space",
        "color_scheme", "separator",
    ]  # fmt: skip
    assert page.buttons() == window.manager.toolbar == expected
    assert list(toolbar_items(window))[:4] == ["Settings", "New tab", "Other", "Shell"]
    others = [page.others.item(row).text() for row in range(page.others.count())]
    assert others[:4] == ["Separator", "Flexible space", "Split down", "Close pane"]
    assert "New tab" not in others and "Quit RoomTerm" in others

    assert saved() == []  # Only tried so far.
    page.window().accept()
    window.manager.apply_settings()
    assert saved() == window.manager.toolbar == expected


def test_double_clicks_in_the_settings(page):
    page.others.setCurrentRow(2)
    page.others.itemDoubleClicked.emit(page.others.item(2))
    assert page.buttons() == [*DEFAULT[:5], "new_tab", *DEFAULT[5:]]
    assert page.shown.currentRow() == 5
    page.shown.setCurrentRow(0)
    page.shown.itemDoubleClicked.emit(page.shown.item(0))
    assert page.buttons() == [*DEFAULT[1:5], "new_tab", *DEFAULT[5:]]
    page._reset()
    assert page.buttons() == DEFAULT


def test_missing_shells_keep_their_place_in_the_settings(window):
    settings.update({toolbar.SETTING: ["shell:Gone", "shell:Shell", "shell:Other", "space"]})
    page = SettingsDialog(window, PROFILES)._toolbar
    assert page.shown.item(0).isHidden() and not page.shown.item(1).isHidden()
    assert page.values()[toolbar.SETTING][0] == "shell:Gone"


def test_changing_the_toolbar_from_its_own_button(window):
    """The button clicked is gone before its click has ended."""
    def choose(dialog):
        page = dialog._toolbar
        page.shown.setCurrentRow(page.buttons().index("settings"))
        page.shown.itemDoubleClicked.emit(page.shown.currentItem())
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        pause(20)
        assert "Settings" not in toolbar_items(window)
        dialog.accept() if accepts else dialog.reject()

    for accepts in (False, True):
        in_dialog(choose)
        click(window, "Settings")
        pause(20)
        assert ("Settings" in toolbar_items(window)) is not accepts
    assert "Settings" in actions(window.title_bar._logo.menu())


@pytest.mark.parametrize("is_elevated", [False, True])
def test_commands_that_are_no_use_have_no_button(start, monkeypatch, is_elevated):
    settings.update({
        toolbar.SETTING: ["reopen_elevated", "sessions", "space"],
        settings.HIDDEN_SHELLS: ["Shell", "Other"],
    })  # fmt: skip
    monkeypatch.setattr(elevation, "is_admin", lambda: True)
    manager = start(is_elevated=is_elevated)
    manager.open_window()
    # Nothing is saved by the windows of the administrator.
    expected = ["space"] if is_elevated else ["Sessions...", "space"]
    assert list(toolbar_items(manager.windows[0])) == expected
