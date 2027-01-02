"""The line around the pane in use and its tab."""

import ctypes

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QWidget

from roomterm import settings
from common import BELOW, RIGHT, TAB, docks, focus, in_dialog, pane
from qt_wait import pause, wait_until


def outlined(window):
    """The panes with the line, which both the terminal and the tab have to draw."""
    with_line = [dock for dock in docks(window) if dock.widget()._outline]
    assert with_line == [dock for dock in docks(window) if dock.tabWidget().property("outlined")]
    return [dock.windowTitle() for dock in with_line]


def expect(window, *names):
    pause(30)
    assert wait_until(lambda: not window._outline_timer.isActive(), 3)
    assert wait_until(lambda: outlined(window) == list(names), 3), outlined(window)


def apply(window, **values):
    settings.update(values)
    window.manager.apply_settings()


def is_joined(window, name):
    """Whether the line can be followed from the terminal along the tab and back."""
    dock = pane(window, name)
    tab, terminal = dock.tabWidget(), dock.widget()
    image, ratio = window.grab().toImage(), window.devicePixelRatioF()
    accent = window.colors.accent

    def has_line(widget, x, y):
        at = (widget.mapTo(window, QPoint()) + QPoint(x, y)) * ratio
        return image.pixelColor(at).name() == accent

    is_below = tab.property("edge") == "bottom"
    near, far = (terminal.height() - 1, 0) if is_below else (0, terminal.height() - 1)
    left = tab.mapTo(window, QPoint()).x() - terminal.mapTo(window, QPoint()).x()
    right = left + tab.width() - 1
    middle, last = terminal.height() // 2, terminal.width() - 1
    beside = [right + 5, last - 5] + ([left - 5] if left >= 5 else [])
    at_tab = 0 if is_below else tab.height() - 1
    return (
        all(has_line(terminal, x, near) for x in (left, right, *beside))
        and not any(has_line(terminal, x, near) for x in range(left + 2, right - 1))
        and all(has_line(terminal, x, y) for x, y in ((0, middle), (last, middle), (9, far)))
        and all(has_line(tab, x, y) for x in (0, tab.width() - 1) for y in (at_tab, 16))
        and has_line(tab, tab.width() // 2, tab.height() - 1 if is_below else 0)
    )


@pytest.fixture
def window(window):
    """With the pane a above the tabs b, c and d."""
    for area, name in ((TAB, "a"), (BELOW, "b"), (TAB, "c"), (TAB, "d")):
        window.add_pane(area).setWindowTitle(name)
    focus(window, pane(window, "d"))
    expect(window, "d")
    return window


def test_line_goes_around_the_terminal_and_its_tab(window):
    size = pane(window, "c").tabWidget().size()
    grid = pane(window, "c").widget().grid_size()
    for position in ("top", "bottom"):
        apply(window, tab_position=position)
        for name in ("a", "b", "c"):  # At the left edge, and between others.
            focus(window, pane(window, name))
            expect(window, name)
            assert wait_until(lambda: is_joined(window, name), 3), (position, name)
    # It takes no room.
    assert pane(window, "c").tabWidget().size() == size
    assert pane(window, "c").widget().grid_size() == grid


def test_line_without_tabs(window):
    apply(window, tab_position="none")
    expect(window, "d")
    terminal = pane(window, "d").widget()
    assert wait_until(lambda: terminal._outline.tab == (0, 0), 3)
    image = terminal.grab().toImage()
    edges = {image.pixelColor(x, 0).name() for x in range(image.width())}
    assert edges == {window.colors.accent}


def test_line_follows_the_tab(window):
    dock = pane(window, "b")
    focus(window, dock)
    dock.setWindowTitle("b with a longer name")
    expect(window, "b with a longer name")
    assert wait_until(lambda: is_joined(window, "b with a longer name"), 3)
    dock.setWindowTitle("b")
    window.show_scheme("GitHub Light")
    expect(window, "b")
    assert wait_until(lambda: is_joined(window, "b"), 3)


def test_line_ends_where_the_tab_is_out_of_sight(window):
    for _ in range(12):
        window.add_pane(TAB)
    first = pane(window, "b")
    focus(window, first)
    bar = first.dockAreaWidget().titleBar().tabBar()
    assert wait_until(lambda: bar.horizontalScrollBar().maximum() > first.tabWidget().width())
    terminal = first.widget()
    assert wait_until(lambda: terminal._outline and terminal._outline.tab[1] > 20)
    bar.horizontalScrollBar().setValue(first.tabWidget().width() - 10)
    assert wait_until(lambda: terminal._outline.tab == (0, 10), 3), terminal._outline
    bar.horizontalScrollBar().setValue(bar.horizontalScrollBar().maximum())
    assert wait_until(lambda: terminal._outline.tab[0] >= terminal._outline.tab[1], 3)


def test_only_with_several_panes_in_view(window):
    pane(window, "a").requestCloseDockWidget()
    expect(window)
    window.add_pane(RIGHT).setWindowTitle("e")
    expect(window, "e")


def test_detached_windows_are_told_apart_by_themselves(window):
    dock = pane(window, "d")
    window._detach(dock)
    focus(window, dock)
    expect(window)  # Alone in its window, which is the active one.
    focus(window, pane(window, "a"))
    expect(window, "a")
    for name in ("b", "c"):
        window.dock_manager.addDockWidget(RIGHT, pane(window, name), dock.dockAreaWidget())
    focus(window, pane(window, "c"))
    expect(window, "c")
    focus(window, pane(window, "a"))
    expect(window)  # Now only the other window shows several.


def test_only_in_the_active_window(window):
    second = window.manager.create_window()
    second.show()
    for area in (TAB, RIGHT):
        second.add_pane(area).setWindowTitle(f"second {area}")
    last = docks(second)[-1]
    focus(second, last)
    expect(second, last.windowTitle())
    expect(window)
    focus(window, pane(window, "d"))
    expect(window, "d")
    expect(second)


def test_not_while_typing_goes_to_another_program(window):
    ctypes.windll.user32.SetFocus(None)
    assert wait_until(lambda: QApplication.activeWindow() is None)
    expect(window)
    focus(window, pane(window, "d"))
    expect(window, "d")
    other = QWidget()
    other.show()
    other.activateWindow()
    assert wait_until(other.isActiveWindow)
    expect(window)


def test_choosing_it_in_the_settings(window):
    seen = []

    def look(dialog):
        def note():
            pause(300)  # Tried after a moment.
            seen.append(outlined(window))

        dialog.activateWindow()
        wait_until(dialog.isActiveWindow)
        box = dialog.pages[1].outline
        seen.append(box.isChecked())
        note()
        box.setChecked(False)
        note()

    def choose(answer, dialog):
        look(dialog)
        getattr(dialog, answer)()

    in_dialog(lambda dialog: choose("reject", dialog))
    window.open_settings()
    assert seen == [True, ["d"], []]
    expect(window, "d")
    in_dialog(lambda dialog: choose("accept", dialog))
    window.open_settings()
    assert seen == [True, ["d"], []] * 2
    expect(window)
    assert settings.get("pane_outline", True) is False
