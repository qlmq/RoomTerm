"""Dragging the rows of the tab list, and the list itself. Run by test_dragging.py: the docking
library asks for the cursor, which is not that of the user only on Qt's offscreen platform."""

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from roomterm import settings
from common import docks, group, pane
from qt_wait import pause
from test_tab_list import LEFT, center, expect, has_list, listed, spot, window  # noqa: F401


@pytest.fixture(autouse=True)
def not_the_cursor_of_the_user():
    assert QGuiApplication.platformName() == "offscreen"


def mouse(widget, kind, at):
    QCursor.setPos(at)
    pause(0)  # Qt tells of that move itself, without a button: that would end the drag.
    none = Qt.MouseButton.NoButton
    QApplication.sendEvent(widget, QMouseEvent(
        kind, QPointF(widget.mapFromGlobal(at)), QPointF(at),
        none if kind == QEvent.Type.MouseMove else LEFT,
        none if kind == QEvent.Type.MouseButtonRelease else LEFT,
        Qt.KeyboardModifier.NoModifier,
    ))  # fmt: skip


def start_drag(window, name, to):
    view = window.tab_list.viewport()
    mouse(view, QEvent.Type.MouseButtonPress, view.mapToGlobal(spot(window, name)))
    mouse(view, QEvent.Type.MouseMove, view.mapToGlobal(spot(window, name) + QPoint(0, 15)))
    for _ in range(2):  # The library shows the places first.
        mouse(view, QEvent.Type.MouseMove, to)
        pause(30)


def drag(window, name, to):
    start_drag(window, name, to)
    mouse(window.tab_list.viewport(), QEvent.Type.MouseButtonRelease, to)
    pause(80)


def drag_in_list(window, name, to, part):
    drag(window, name, window.tab_list.viewport().mapToGlobal(spot(window, to, part)))


def test_sorting_in_the_list(window):
    drag_in_list(window, "a", "c", 1)
    expect(window, [["b", "c", "a+*"], ["d+"]])
    drag_in_list(window, "a", "b", 0)
    expect(window, [["a+*", "b", "c"], ["d+"]])
    drag_in_list(window, "a", "b", 0.1)  # Where it is already.
    drag_in_list(window, "d", "d", 1)
    assert listed(window)[1:] == [["d+"]] and len(docks(window)) == 4
    drag_in_list(window, "b", "d", 0)
    expect(window, [["a+", "c"], ["b+*", "d"]])
    drag_in_list(window, "b", "a", 1)
    drag_in_list(window, "d", "a", 0)  # The last one of its group.
    expect(window, [["d+*", "a", "b", "c"]])


@pytest.mark.parametrize("position", ["top", "none"])
def test_dragging_from_the_list_to_the_panes(window, position):
    settings.update({"tab_position": position})
    window.manager.apply_settings()
    pause(50)
    first, last = pane(window, "a"), pane(window, "d")
    pid = first.widget().session.pid
    drag(window, "a", center(last.widget()))
    expect(window, [["b", "c+"], ["a+*", "d"]])
    assert group(first) == [first, last]
    drag(window, "a", QPoint(1500, 1000))  # Outside.
    expect(window, [["b", "c+"], ["d+"], ["a+*"]])
    assert first.isFloating() and first.widget().session.pid == pid
    drag_in_list(window, "a", "b", 0)  # And back.
    expect(window, [["a+*", "b", "c"], ["d+"]])
    assert not first.isInFloatingContainer() and not window.dock_manager.floatingWidgets()


def test_dragged_panes_keep_the_position_of_the_tabs(window):
    first, last = pane(window, "a"), pane(window, "d")
    window.set_tab_position(last, "bottom")

    def is_below(dock):
        area = dock.dockAreaWidget()
        return area.titleBar().geometry().center().y() > area.height() / 2

    drag(window, "a", center(last.widget()))
    assert group(first) == [first, last] and is_below(first)
    # To the left of c, into a place of its own: the library shows where to drop it.
    other = pane(window, "c")
    middle = center(other.widget())
    start_drag(window, "a", middle)
    marks = [
        center(mark)
        for mark in window.findChildren(QLabel)
        if mark.property("dockWidgetArea") == ads.LeftDockWidgetArea.value and mark.isVisible()
    ]
    to = min(marks, key=lambda mark: (mark - middle).manhattanLength())
    view = window.tab_list.viewport()
    mouse(view, QEvent.Type.MouseMove, to)
    mouse(view, QEvent.Type.MouseButtonRelease, to)
    pause(80)
    assert group(first) == [first] and not first.isInFloatingContainer()
    assert center(first.widget()).x() < center(other.widget()).x()
    assert is_below(first) and is_below(last) and not is_below(other)
    drag_in_list(window, "a", "c", 1)
    assert group(first) == [pane(window, "b"), other, first] and not is_below(first)


def test_drag_ends_with_esc_or_the_pane(window):
    before = listed(window)
    start_drag(window, "a", center(pane(window, "d").widget()))
    QTest.keyClick(window, Qt.Key.Key_Escape)
    pause(30)
    assert window.tab_list._preview is None
    at = center(pane(window, "d").widget())
    mouse(window.tab_list.viewport(), QEvent.Type.MouseButtonRelease, at)
    pause(50)
    assert listed(window) == before
    start_drag(window, "a", center(pane(window, "d").widget()))
    pane(window, "a").closeDockWidget()  # As when its shell ends.
    pause(50)
    assert window.tab_list._preview is None and listed(window) == [["b", "c+"], ["d+*"]]


def test_dragging_the_heading(window):
    """With the mouse, onto a pane and out of the window."""
    tab = window._list_dock.tabWidget()

    def drag_heading(to):
        start = tab.mapToGlobal(QPoint(15, 10))
        kinds = QEvent.Type
        for kind, at in (
            (kinds.MouseButtonPress, start), (kinds.MouseMove, start + QPoint(30, 30)),
            (kinds.MouseMove, to), (kinds.MouseMove, to), (kinds.MouseButtonRelease, to),
        ):  # fmt: skip
            mouse(tab, kind, at)
            pause(30)
        pause(60)

    drag_heading(center(pane(window, "d").widget()))
    widgets = pane(window, "c").widget(), window.tab_list, pane(window, "d").widget()
    x = [center(widget).x() for widget in widgets]
    assert x == sorted(x) and not window._docks_in(window._list_dock.dockAreaWidget())
    assert window.focused_pane().widget().hasFocus()
    drag_heading(QPoint(1500, 1000))
    assert window._list_dock.isFloating() and has_list(window)
    expect(window, [["a", "b", "c+"], ["d+*"]])
