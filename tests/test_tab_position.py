"""Where the tabs of each group are: as the settings say, or as chosen for the group."""

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from roomterm import elevation, settings
from roomterm.session_store import window_from_json, window_to_json
from common import BELOW, RIGHT, TAB, actions, docks, focus, pane, toolbar_items
from qt_wait import pause, wait_until

LEFT = ads.LeftDockWidgetArea


def places(window):
    """Where the tabs of each pane are seen."""
    def place(dock):
        area = dock.dockAreaWidget()
        bar = area.titleBar()
        if bar.height() == 0:
            return "none"
        assert bar.height() >= 30
        return "bottom" if bar.geometry().center().y() > area.height() / 2 else "top"

    return {dock.windowTitle(): place(dock) for dock in docks(window)}


def expect(window, **expected):
    # A pane takes over the position of its new group only once the library is done.
    wait_until(lambda: not window._list_timer.isActive() and places(window) == expected, 3)
    assert places(window) == expected


def choose_in_settings(window, position):
    settings.update({"tab_position": position})
    window.manager.apply_settings()


def choose(window, name, position):
    window.set_tab_position(pane(window, name), position)


def marked(window, name):
    """What is chosen for the pane, as its menu shows."""
    menu = window._create_position_menu(pane(window, name), window)
    (chosen,) = (action.text() for action in menu.actions() if action.isChecked())
    assert [chosen] == [a.text() for a in menu.actions() if not a.icon().isNull()]
    menu.deleteLater()
    return chosen


@pytest.fixture
def window(window):
    """With the tabs a and b, to the right of them c, and below that d."""
    for area, name in ((TAB, "a"), (TAB, "b"), (RIGHT, "c"), (BELOW, "d")):
        window.add_pane(area).setWindowTitle(name)
    expect(window, a="top", b="top", c="top", d="top")
    return window


def test_choosing_in_the_menus(window):
    def choose_in(menu, position):
        (submenu,) = (a.menu() for a in menu.actions() if a.text() == "Tab position")
        actions(submenu)[position].trigger()
        menu.close()

    choose_in(window._create_tab_menu(pane(window, "a").tabWidget()), "Bottom")
    expect(window, a="bottom", b="bottom", c="top", d="top")
    choose_in(window._create_bar_menu(pane(window, "c").dockAreaWidget()), "Hidden")
    expect(window, a="bottom", b="bottom", c="none", d="top")
    assert [marked(window, name) for name in "abc"] == ["Bottom", "Bottom", "Hidden"]
    assert marked(window, "d") == "Same as in the settings (Top)"
    # The tab is not there now, but its row in the list has the same menu.
    window.tab_list.menu_requested.emit(pane(window, "c").objectName(), QPoint(10, 10))
    choose_in(QApplication.activePopupWidget(), "Same as in the settings (Top)")
    expect(window, a="bottom", b="bottom", c="top", d="top")
    assert settings.get("tab_position", "") == ""


def test_settings_are_for_the_others(window):
    choose(window, "a", "bottom")
    choose(window, "c", "top")
    choose_in_settings(window, "none")
    expect(window, a="bottom", b="bottom", c="top", d="none")
    choose_in_settings(window, "bottom")
    expect(window, a="bottom", b="bottom", c="top", d="bottom")
    choose(window, "a", "")
    choose_in_settings(window, "top")
    expect(window, a="top", b="top", c="top", d="top")


def test_new_panes(window):
    choose(window, "c", "bottom")
    beside = pane(window, "c").dockAreaWidget()
    window.add_pane(TAB, beside=beside).setWindowTitle("tab")
    window.add_pane(RIGHT, beside=beside).setWindowTitle("split")
    # At once, so that nothing is seen to move.
    edges = [pane(window, name).tabWidget().property("edge") for name in ("tab", "split")]
    assert edges == ["bottom", "top"]
    expect(window, a="top", b="top", c="bottom", d="top", tab="bottom", split="top")
    assert marked(window, "split") == "Same as in the settings (Top)"


def test_panes_bring_it_along(window):
    """As by dragging them."""
    manager = window.dock_manager
    a, b, c, d = (pane(window, name) for name in "abcd")
    choose(window, "a", "none")
    choose(window, "c", "bottom")
    manager.addDockWidget(LEFT, c)  # To a place of its own.
    expect(window, a="none", b="none", c="bottom", d="top")
    manager.addDockWidget(LEFT, a)  # Away from its group.
    expect(window, a="none", b="none", c="bottom", d="top")
    manager.addDockWidget(TAB, d, c.dockAreaWidget(), 0)  # Among others, as the first one.
    expect(window, a="none", b="none", c="bottom", d="bottom")
    choose(window, "d", "")
    manager.addDockWidget(TAB, b, c.dockAreaWidget())
    expect(window, a="none", b="top", c="top", d="top")
    assert [marked(window, name) for name in "bcd"] == ["Same as in the settings (Top)"] * 3
    choose(window, "b", "bottom")
    c.closeDockWidget()  # The group stays as it is without the one it began with.
    expect(window, a="none", b="bottom", d="bottom")


def test_detached_panes(window):
    a, c, d = (pane(window, name) for name in "acd")
    choose(window, "a", "bottom")
    a.dockAreaWidget().setFloating()
    c.setFloating()
    pause(50)
    assert places(window)["a"] == places(window)["b"] == "bottom"
    window.dock_manager.addDockWidget(TAB, d, c.dockAreaWidget())
    choose(window, "c", "none")
    pause(50)
    assert places(window) == {"a": "bottom", "b": "bottom", "c": "none", "d": "none"}
    window.dock_manager.addDockWidget(RIGHT, d)
    window.dock_manager.addDockWidget(RIGHT, c)
    expect(window, a="bottom", b="bottom", c="none", d="none")


def test_saved_with_the_window(window, start):
    choose(window, "a", "bottom")
    choose(window, "c", "none")
    pane(window, "b").setFloating()
    window.dock_manager.addDockWidget(TAB, pane(window, "d"), pane(window, "b").dockAreaWidget())
    choose(window, "b", "top")
    pause(50)
    before = places(window)
    assert before == {"a": "bottom", "b": "top", "c": "none", "d": "top"}
    window.manager.quit()
    settings.update({"tab_position": "bottom"})
    (again,) = start(restore=True).windows
    expect(again, **before)
    choose(again, "b", "")  # Together with d still.
    expect(again, **before | {"b": "bottom", "d": "bottom"})


def test_sessions_with_other_positions(window):
    choose(window, "a", "bottom")
    saved = window_to_json(window.state({}))
    (first, second, third, last) = saved["panes"]
    assert first["tab_position"] == second["tab_position"] == "bottom"
    first["tab_position"] = second["tab_position"] = "sideways"  # From the future.
    third["tab_position"] = "none"
    del last["tab_position"]  # From before panes had one.
    again = window.manager.create_window()
    again.restore(window_from_json(saved))
    again.show()
    assert pane(again, "c").dockAreaWidget().titleBar().maximumHeight() == 0  # At once.
    expect(again, a="top", b="top", c="none", d="top")
    assert marked(again, "a") == marked(again, "d") == "Same as in the settings (Top)"


def test_moving_to_another_window(window):
    manager = window.manager
    choose(window, "b", "bottom")
    choose(window, "c", "none")
    window.move_pane(pane(window, "c"))
    other = manager.windows[-1]
    expect(other, c="none")
    choose(other, "c", "top")
    window.move_pane(pane(window, "b"), other)  # It becomes a tab there.
    expect(other, c="top", b="top")
    expect(window, a="bottom", d="top")


def test_reopening_a_pane(window):
    choose(window, "a", "none")
    choose(window, "d", "bottom")
    for name in "ab":
        pane(window, name).closeDockWidget()
    focus(window, pane(window, "d"))
    window.reopen_pane()
    expect(window, b="bottom", c="top", d="bottom")
    for name in "bcd":
        pane(window, name).closeDockWidget()
    pause(30)
    assert not docks(window)
    window._closed_panes.pop()
    window.reopen_pane()  # Without others, it is where its own were.
    expect(window, c="top")
    choose(window, "c", "none")
    pane(window, "c").closeDockWidget()
    pause(30)
    window.reopen_pane()
    expect(window, c="none")


def test_command(window):
    window.manager.show_toolbar(["tab_position"])
    pause(0)
    focus(window, pane(window, "c"))
    window._commands["tab_position"].trigger()
    menu = QApplication.activePopupWidget()
    actions(menu)["Hidden"].trigger()
    menu.close()
    expect(window, a="top", b="top", c="none", d="top")
    QTest.mouseClick(toolbar_items(window)["Tab position..."], Qt.MouseButton.LeftButton)
    menu = QApplication.activePopupWidget()
    actions(menu)["Bottom"].trigger()
    menu.close()
    expect(window, a="top", b="top", c="bottom", d="top")
    for dock in docks(window):
        dock.closeDockWidget()
    pause(30)
    window._commands["tab_position"].trigger()  # Nothing to do without a pane.
    assert QApplication.activePopupWidget() is None


def test_menu_of_the_window(window):
    """Even without tabs and the tab list, there is a way to have them back."""
    choose_in_settings(window, "none")
    dock = pane(window, "c")
    focus(window, dock)
    actions(window.title_bar._logo.menu())["Tab position..."].trigger()
    menu = QApplication.activePopupWidget()
    corner = menu.mapToGlobal(QPoint()) - dock.mapToGlobal(QPoint())
    assert 0 <= corner.x() < 50 and 0 <= corner.y() < 50  # Shows which pane it is for.
    actions(menu)["Top"].trigger()
    menu.close()
    expect(window, a="none", b="none", c="top", d="none")


def test_reopening_as_administrator(window, start, monkeypatch):
    choose(window, "a", "bottom")
    choose(window, "c", "none")
    requests = []
    monkeypatch.setattr(elevation, "start", lambda request, _parent: requests.append(request))
    window.manager.reopen_elevated(window)
    (state,) = elevation.from_arguments(elevation.to_arguments(requests[0])).windows
    manager = start(is_elevated=True)
    again = manager.create_window()
    again.restore(state)
    again.show()
    expect(again, a="bottom", b="bottom", c="none", d="top")
    choose(again, "c", "bottom")
    expect(again, a="bottom", b="bottom", c="bottom", d="top")


def test_pane_that_ends_while_its_menu_is_open(window):
    dock = pane(window, "c")
    dock.closeDockWidget()
    pause(30)
    window.set_tab_position(dock, "none")  # Not by the menu, which only prints errors.
    expect(window, a="top", b="top", d="top")


def test_look_of_the_tabs(window):
    """The line of the pane used last is away from the terminal, and the text makes room."""
    dock = pane(window, "d")
    focus(window, dock)
    tab, accent = dock.tabWidget(), window.colors.accent
    label = tab.findChild(QLabel, "dockWidgetTabLabel")
    heights = {}
    for own, default in (("bottom", "top"), ("top", "bottom"), ("", "bottom"), ("", "top")):
        choose_in_settings(window, default)
        choose(window, "d", own)
        pause(50)
        image = tab.grab().toImage()  # Larger than the tab on a scaled display.
        colors = [image.pixelColor(image.width() // 2, y) for y in (0, image.height() - 1)]
        is_below = (own or default) == "bottom"
        assert [color.name() == accent for color in colors] == [not is_below, is_below]
        heights.setdefault(own or default, set()).add(label.geometry().center().y())
    assert len(heights["top"]) == len(heights["bottom"]) == 1
    assert heights["top"].pop() - heights["bottom"].pop() == 2


def test_heading_of_the_list_follows_the_settings(window):
    window.toggle_tab_list()
    choose(window, "a", "none")
    for position, expected in (("top", "top"), ("bottom", "bottom"), ("none", "top")):
        choose_in_settings(window, position)
        pause(50)
        area = window._list_dock.dockAreaWidget()
        heading = area.titleBar().geometry()
        assert heading.height() >= 20
        assert (heading.center().y() > area.height() / 2) == (expected == "bottom")
