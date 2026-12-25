"""The custom title bar must still behave like a native one; needs a display."""

import ctypes
from ctypes import wintypes

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest

from roomterm import native_frame as nf
from common import TAB, toolbar_items
from qt_wait import pause, wait_until

user32 = ctypes.windll.user32


@pytest.fixture
def window(window):
    window.add_pane(TAB)
    pause(50)
    return window


def hit(window, x, y):
    """Hit-test a physical screen position."""
    return user32.SendMessageW(
        int(window.winId()), nf.WM_NCHITTEST, 0, (y & 0xFFFF) << 16 | x & 0xFFFF
    )


def hit_widget(window, widget):
    scale = window.devicePixelRatioF()
    center = widget.mapTo(window, widget.rect().center())
    point = wintypes.POINT(int(center.x() * scale), int(center.y() * scale))
    user32.ClientToScreen(int(window.winId()), ctypes.byref(point))
    return hit(window, point.x, point.y)


def test_hit_testing(window):
    bar = window.title_bar
    rect = wintypes.RECT()
    user32.GetWindowRect(int(window.winId()), ctypes.byref(rect))
    middle = (rect.left + rect.right) // 2
    assert hit(window, middle, rect.top + 20) == nf.HTCAPTION
    assert hit(window, middle, rect.top + 1) == nf.HTTOP
    assert hit(window, rect.left + 2, (rect.top + rect.bottom) // 2) == 10  # HTLEFT
    assert hit_widget(window, bar.maximize_button) == nf.HTMAXBUTTON
    assert hit_widget(window, bar._close) == nf.HTCLIENT
    assert hit_widget(window, bar._logo) == nf.HTCLIENT
    assert hit_widget(window, toolbar_items(window)["Split right"]) == nf.HTCLIENT


def test_maximize_button_toggles_within_the_screen(window):
    normal = window.geometry()
    for maximized in (True, False):
        for message in (nf.WM_NCLBUTTONDOWN, nf.WM_NCLBUTTONUP):
            user32.SendMessageW(int(window.winId()), message, nf.HTMAXBUTTON, 0)
        expected = window.screen().availableGeometry() if maximized else normal
        assert wait_until(
            lambda: window.isMaximized() == maximized and window.geometry() == expected
        )
    pause(50)
    assert window.geometry() == normal


def test_tool_button_opens_a_pane(window):
    QTest.mouseClick(toolbar_items(window)["Split down"], Qt.MouseButton.LeftButton)
    assert len(window.terminals()) == 2


def test_logo_menu_restarts(window, tmp_path):
    assert not window.manager.restart_requested
    menu = window.title_bar._logo.menu()
    # The button waits for the menu to close, so choose from a timer.
    opened = []

    def choose():
        opened.append(menu.isVisible())
        menu.setActiveAction(next(a for a in menu.actions() if "Restart" in a.text()))
        QTest.keyClick(menu, Qt.Key.Key_Return)

    QTimer.singleShot(50, choose)
    QTest.mouseClick(window.title_bar._logo, Qt.MouseButton.LeftButton)
    assert wait_until(lambda: window.manager.restart_requested)
    assert opened == [True]
    assert not window.isVisible()
    assert (tmp_path / "session.json").is_file()


def test_title_bar_still_works_after_a_pane_was_dragged(window):
    # The docking library does this when a drag starts.
    window.dock_manager.winId()
    pause(20)
    bar = window.title_bar
    assert not bar.internalWinId()
    center = bar.rect().center()
    scale = window.devicePixelRatioF()
    point = wintypes.POINT(int(center.x() * scale), int(center.y() * scale))
    child_from_point = user32.ChildWindowFromPoint
    child_from_point.argtypes = (wintypes.HWND, wintypes.POINT)
    child_from_point.restype = wintypes.HWND
    assert child_from_point(int(window.winId()), point) == int(window.winId())
