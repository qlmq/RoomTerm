"""Where the tabs are, and the list of all panes at the side. Dragging is in
test_dragging.py."""

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QSplitter

from roomterm import settings
from roomterm.session_store import window_from_json, window_to_json
from roomterm.settings_dialog import SettingsDialog
from common import BELOW, RIGHT, TAB, actions, docks, focus, in_use, pane
from qt_wait import pause, wait_until

LEFT, MIDDLE = Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton


def listed(window):
    """The titles by group; the shown ones with a +, the focused one with a *."""
    def text(entry):
        return entry.title + "+" * entry.is_shown + "*" * entry.is_focused

    return [[text(entry) for entry in entries] for entries in window.tab_list._groups]


def expect(window, panes):
    wait_until(lambda: listed(window) == panes, 3)
    assert listed(window) == panes


@pytest.fixture
def window(window):
    """With the tabs a, b and c, and to the right of them d."""
    settings.update({"tab_list": True})
    window.manager.apply_settings()
    for area, name in ((TAB, "a"), (TAB, "b"), (TAB, "c"), (RIGHT, "d")):
        window.add_pane(area).setWindowTitle(name)
    focus(window, pane(window, "d"))
    expect(window, [["a", "b", "c+"], ["d+*"]])
    return window


def spot(window, name, part=0.5):
    """In the row of the pane, from its top (0) to its bottom (1)."""
    view = window.tab_list
    rows = (view.item(row) for row in range(view.count()))
    (rect,) = (view.visualItemRect(item) for item in rows if item.text() == name)
    return QPoint(rect.center().x(), round(rect.top() + part * (rect.height() - 1)))


def click(window, name, button=LEFT):
    QTest.mouseClick(window.tab_list.viewport(), button, pos=spot(window, name))
    pause(30)


def center(widget):
    return widget.mapToGlobal(widget.rect().center())


def bar(dock):
    return dock.dockAreaWidget().titleBar()


def test_position_of_the_tabs(window):
    for position in ("bottom", "none", "top", "none", "bottom"):
        settings.update({"tab_position": position})
        window.manager.apply_settings()
        window.add_pane(BELOW)  # Places made later are like the others.
        pause(50)
        pane(window, "a").setFloating()
        pause(30)
        for dock in docks(window):
            title, terminal = bar(dock), dock.widget()
            if not dock.isCurrentTab() or dock.isFloating():  # Has no tab when alone.
                continue
            if position == "none":
                assert title.height() == 0
                continue
            assert title.height() >= 30
            assert (center(title).y() > center(terminal).y()) == (position == "bottom")
    assert settings.get("tab_position", "") == "bottom"


def test_choosing_in_the_list(window):
    click(window, "a")
    expect(window, [["a+*", "b", "c"], ["d+"]])
    assert pane(window, "a").widget().hasFocus()
    click(window, "b", MIDDLE)
    expect(window, [["a+*", "c"], ["d+"]])
    view, row = window.tab_list, spot(window, "d")
    close = view.close_rect(view.visualItemRect(view.itemAt(row))).center()
    QTest.mouseClick(view.viewport(), LEFT, pos=close)
    expect(window, [["a+*", "c"]])
    pane(window, "c").setWindowTitle("new")
    expect(window, [["a+*", "new"]])
    QTest.mouseDClick(view.viewport(), LEFT, pos=QPoint(20, view.viewport().height() - 5))
    expect(window, [["a", "new", "Shell+*"]])


def test_menu_of_the_list(window):
    window.tab_list.menu_requested.emit("pane-1", QPoint(10, 10))
    menu = QApplication.activePopupWidget()
    assert "Rename tab..." in actions(menu)
    menu.close()


def test_list_follows_the_tabs(window):
    pane(window, "d").setFloating()
    expect(window, [["a", "b", "c+"], ["d+*"]])
    area = pane(window, "a").dockAreaWidget()
    area.setFloating()
    expect(window, [["a", "b", "c+*"], ["d+"]])  # The windows in the order of the panes.
    area.titleBar().tabBar().tabMoved.emit(0, 0)
    assert wait_until(lambda: not window._list_timer.isActive())


def resize_list(window, size):
    """As by dragging the edge of the list."""
    area = window._list_dock.dockAreaWidget()
    splitters = window.findChildren(QSplitter)
    splitter = next(each for each in splitters if each.indexOf(area) >= 0)
    sizes = splitter.sizes()
    others = (sum(sizes) - size) // (len(sizes) - 1)
    splitter.setSizes([size if n == splitter.indexOf(area) else others for n in range(len(sizes))])


def has_list(window):
    assert window._commands["tab_list"].isChecked() != window._list_dock.isClosed()
    if window.isVisible() and not window._list_dock.isFloating():
        assert window._list_tab.isVisible() != window._list_dock.isClosed()
    return not window._list_dock.isClosed()


def test_list_is_shown_and_hidden_in_one_window(window):
    manager = window.manager
    manager.open_window()
    other = manager.windows[-1]
    window._commands["tab_list"].trigger()
    assert not has_list(window) and has_list(other)
    assert settings.get("tab_list", False) is True  # For the others and new ones.
    manager.open_window()
    assert has_list(manager.windows[-1])
    settings.update({"tab_height": 40})  # Other settings leave it alone.
    manager.apply_settings()
    assert not has_list(window) and has_list(other)
    window._commands["tab_list"].trigger()
    expect(window, [["a", "b", "c+"], ["d+*"]])
    settings.update({"tab_list": False})  # As the settings said, so it follows them.
    manager.apply_settings()
    assert not has_list(window) and not has_list(other)


def test_list_is_saved_with_the_window(window, start):
    window.manager.open_window()
    window.manager.open_window()
    second, third = (w for w in window.manager.windows if w is not window)
    for each, width in ((window, 260), (second, 180)):
        resize_list(each, width)
    pause(50)
    widths = window.tab_list.width(), second.tab_list.width()
    assert widths[0] > widths[1] + 50
    second.toggle_tab_list()  # Hidden, but keeps its width.
    window.name, second.name, third.name = "first", "second", "third"
    window.manager.quit()
    again = {each.name: each for each in start(restore=True).windows}
    pause(100)
    assert [has_list(again[name]) for name in ("first", "second", "third")] == [True, False, True]
    assert abs(again["first"].tab_list.width() - widths[0]) <= 2
    again["second"].toggle_tab_list()
    pause(50)
    assert abs(again["second"].tab_list.width() - widths[1]) <= 2


LEFT_SIDE, RIGHT_SIDE, TOP = (
    ads.LeftDockWidgetArea, ads.RightDockWidgetArea, ads.TopDockWidgetArea,
)  # fmt: skip


def move_list(window, side, beside=None):
    """As by dragging its heading."""
    area = beside.dockAreaWidget() if beside else None
    window.dock_manager.addDockWidget(side, window._list_dock, area)
    pause(60)


def place(window):
    """Where the list is, seen from the first pane that is shown."""
    first = next(dock for dock in docks(window) if dock.isCurrentTab())
    listed, terminal = center(window.tab_list), center(first.widget())
    if abs(listed.x() - terminal.x()) > abs(listed.y() - terminal.y()):
        return "left" if listed.x() < terminal.x() else "right"
    return "top" if listed.y() < terminal.y() else "bottom"


def test_moving_the_list(window, start):
    groups = listed(window)
    resize_list(window, 230)
    pause(50)
    for side, name in ((RIGHT_SIDE, "right"), (TOP, "top"), (BELOW, "bottom"), (LEFT_SIDE, "left")):
        move_list(window, side)
        assert place(window) == name
        if name in ("left", "right"):
            assert abs(window.tab_list.width() - 230) <= 2
        assert sorted(listed(window)) == sorted(groups)  # It is not a pane itself.
    assert len(docks(window)) == len(window.terminals()) == 4
    move_list(window, RIGHT_SIDE)
    for _ in range(2):
        window.toggle_tab_list()
        pause(30)
    assert place(window) == "right" and abs(window.tab_list.width() - 230) <= 2
    window.manager.quit()
    again = start(restore=True).windows[0]
    pause(100)
    assert place(again) == "right" and abs(again.tab_list.width() - 230) <= 2


def test_list_keeps_its_size(window):
    resize_list(window, 230)
    pause(50)
    window.resize(1400, 700)
    pause(50)
    window.add_pane(RIGHT)
    window.add_pane(BELOW)
    pause(50)
    window.resize(900, 700)
    pause(50)
    assert abs(window.tab_list.width() - 230) <= 2


def test_new_panes_share_the_room_beside_the_list(window):
    pane(window, "d").closeDockWidget()
    pause(30)
    window.add_pane(RIGHT, beside=pane(window, "a").dockAreaWidget())
    window.add_pane(RIGHT)
    pause(30)
    widths = [dock.width() for dock in docks(window) if dock.isCurrentTab()]
    assert len(widths) == 3 and max(widths) - min(widths) <= 4


def test_list_stays_out_of_the_tabs(window):
    settings.update({"tab_position": "none"})
    window.manager.apply_settings()
    move_list(window, TAB, pane(window, "d"))
    assert not window._docks_in(window._list_dock.dockAreaWidget())
    assert 20 <= bar(window._list_dock).height() <= 28 and bar(pane(window, "d")).height() == 0
    assert window._list_dock.dockAreaWidget().allowedAreas() == ads.OuterDockAreas


@pytest.mark.parametrize("mode", ["always", "hover", "never"])
def test_heading_has_no_close_button(window, mode):
    settings.update({"tab_close_button": mode})
    window.manager.apply_settings()
    for _ in range(2):
        window.toggle_tab_list()
        pause(30)
    button = window._list_tab.findChild(QAbstractButton, "tabCloseButton")
    assert button.size().isEmpty()


def gets_the_keyboard_back(window, name):
    """Once the new window of the list has come to the front."""
    return not window._keyboard_timer.isActive() and in_use(window) == name


def test_detached_list(window, start):
    window._list_dock.setFloating()
    assert wait_until(lambda: gets_the_keyboard_back(window, "d"))
    expect(window, [["a", "b", "c+"], ["d+*"]])
    click(window, "a")
    assert in_use(window) == "a"
    floating = window._list_dock.floatingDockContainer()
    floating.activateWindow()
    assert wait_until(floating.isActiveWindow) and not in_use(window)
    window.toggle_tab_list()
    assert wait_until(lambda: in_use(window) == "a")
    assert not has_list(window) and not floating.isVisible()
    window.toggle_tab_list()
    pause(50)
    assert has_list(window) and window._list_dock.isFloating()
    assert in_use(window) == "a"
    window.manager.quit()
    again = start(restore=True).windows[0]
    pause(100)
    assert again._list_dock.isFloating() and has_list(again) and len(docks(again)) == 4
    again._list_dock.requestCloseDockWidget()  # As with its close button.
    pause(30)
    assert not has_list(again) and again.has_list is False


def test_list_dragged_out_of_a_detached_window(window):
    detached = pane(window, "d")
    detached.setFloating()
    move_list(window, RIGHT_SIDE, detached)
    window._list_dock.setFloating()
    assert wait_until(lambda: gets_the_keyboard_back(window, "d"))
    assert window._list_dock.isFloating() and detached.isFloating()


def detach_with_hidden_list(window):
    """The pane d is the only one in its window then, with the list out of sight."""
    detached = pane(window, "d")
    detached.setFloating()
    move_list(window, RIGHT_SIDE, detached)
    window.toggle_tab_list()
    focus(window, detached)
    return detached


def empty_windows(window):
    """Detached ones with nothing to see in them."""
    used = [dock.window() for dock in (*docks(window), window._list_dock) if not dock.isClosed()]
    detached = window.dock_manager.floatingWidgets()
    return [each for each in detached if each.isVisible() and each not in used]


@pytest.mark.parametrize("others", ["abc", ""])
def test_closing_a_pane_detached_with_the_hidden_list(window, others):
    """Their window is hidden then, not gone, and would go on getting what is typed."""
    detach_with_hidden_list(window)
    for name in set("abc") - set(others):
        pane(window, name).closeDockWidget()
    window.close_current_pane()
    in_front = "c" if others else None
    assert wait_until(lambda: window.isActiveWindow() and in_use(window) == in_front)
    assert not empty_windows(window)


def test_moving_a_pane_away_from_the_hidden_list(window):
    """Their window has nothing to show then. The list comes back in it."""
    detached = detach_with_hidden_list(window)
    beside = pane(window, "a").dockAreaWidget()
    window.dock_manager.addDockWidgetTabToArea(detached, beside)  # As by dragging it there.
    assert wait_until(lambda: not empty_windows(window))
    assert wait_until(lambda: window.isActiveWindow() and in_use(window) == "d")
    window.toggle_tab_list()
    assert wait_until(window.tab_list.isVisible) and window._list_dock.isFloating()


def test_detaching_what_is_detached_already(window):
    """It would only leave the hidden list behind, in a window of its own."""
    detached = detach_with_hidden_list(window)
    floating, other = detached.floatingDockContainer(), pane(window, "c")

    def detach(command):
        window._commands[command].trigger()
        pause(50)
        assert not empty_windows(window)
        return [dock.floatingDockContainer() is floating for dock in (detached, other)]

    assert detach("detach_tab") == detach("detach_group") == [True, False]
    window.dock_manager.addDockWidgetTabToArea(other, detached.dockAreaWidget())
    focus(window, other)
    assert detach("detach_group") == [True, True]
    assert detach("detach_tab") == [True, False]


def test_clicks_on_the_heading_do_nothing_to_panes(window):
    for watched in (bar(window._list_dock), window._list_dock.tabWidget()):
        for button in (LEFT, MIDDLE):
            window.eventFilter(watched, QMouseEvent(
                QEvent.Type.MouseButtonDblClick, QPointF(5, 5), QPointF(5, 5), button, button,
                Qt.KeyboardModifier.NoModifier,
            ))  # fmt: skip
    position = QPoint(5, 5)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position, position)
    assert window.eventFilter(bar(window._list_dock), event)
    assert QApplication.activePopupWidget() is None and len(docks(window)) == 4


def test_list_alone_in_the_window(window):
    move_list(window, RIGHT_SIDE)
    for dock in docks(window):
        dock.closeDockWidget()
    pause(50)
    assert not docks(window) and window.tab_list.isVisible()
    QTest.mouseDClick(window.tab_list.viewport(), LEFT, pos=QPoint(20, 20))
    pause(50)
    assert len(docks(window)) == 1 and place(window) == "right"
    assert window.tab_list.width() < window.width() / 3


def test_layout_from_before_the_list_was_in_it(window, start):
    saved = window_to_json(window.state({}))
    window.dock_manager.removeDockWidget(window._list_dock)
    old = window_to_json(window.state({}))
    saved["dock_state"] = old["dock_state"]
    for is_shown in (True, False):
        again = window.manager.create_window()
        again.restore(window_from_json(saved | {"has_list": is_shown}))
        again.resize(1000, 600)
        again.show()
        pause(100)
        assert has_list(again) == is_shown and len(docks(again)) == 4
        if not is_shown:
            again.toggle_tab_list()
            pause(50)
        assert place(again) == "left" and abs(again.tab_list.width() - 200) <= 2


def test_session_from_before_windows_had_their_own_list(window):
    saved = window_to_json(window.state({}))
    del saved["has_list"], saved["list_width"], saved["list_height"]
    state = window_from_json(saved)
    assert state.has_list is None and state.list_width == 0


def test_layout_is_listed_in_order_after_a_restart(window, start):
    window.add_pane(BELOW).setWindowTitle("e")
    window.manager.quit()
    again = start(restore=True).windows[0]
    assert wait_until(lambda: listed(again) and len(sum(listed(again), [])) == 5)
    names = [[text.rstrip("+*") for text in entries] for entries in listed(again)]
    assert names == [["a", "b", "c"], ["d"], ["e"]]


def test_hiding_the_tabs_offers_the_list(window):
    settings.update({"tab_list": False})
    window.manager.apply_settings()
    page = SettingsDialog(window, window.manager.profiles).pages[1]
    assert not page.tab_list.isChecked()
    page.tab_position.setCurrentIndex(page.tab_position.findData("none"))
    tabs = page.chosen().tabs
    assert tabs.has_list and tabs.position == "none"


def test_tabs_that_nearly_fit_come_to_rest(window):
    """The button for all tabs came and went forever, each time changing their room."""
    resized = []

    class Watcher(QObject):
        def eventFilter(self, _watched, event):
            if event.type() == QEvent.Type.Resize:
                resized.append(event.type())
            return False

    watcher = Watcher()
    tabs = [pane(window, name) for name in "abc"]
    for dock in tabs:
        dock.setWindowTitle(f"A longer title for {dock.objectName()}")
        dock.tabWidget().installEventFilter(watcher)
    pane(window, "d").closeDockWidget()
    pause(20)
    area = tabs[0].dockAreaWidget()
    button = area.titleBar().findChild(QAbstractButton, "tabsMenuButton")
    needed = sum(dock.tabWidget().sizeHint().width() for dock in tabs)
    seen = set()
    for width in range(int(needed * 1.8) + 200, int(needed * 2.4) + 200, 10):
        window.resize(width, 400)
        beside = window.add_pane(RIGHT, beside=area)
        pause(12)
        resized.clear()
        pause(8)
        assert len(resized) < 6, width
        seen.add(button.isVisible())
        beside.closeDockWidget()
    assert seen == {False, True}
