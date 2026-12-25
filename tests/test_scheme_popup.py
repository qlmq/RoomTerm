"""The button that changes the color scheme."""

import ctypes
from ctypes import wintypes

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication

from roomterm import elevation, native_frame, settings, theme
from roomterm.appearance import COLOR_SCHEMES
from roomterm.scheme_list import SchemePopup
from roomterm.session_store import load_session, window_from_json, window_to_json
from common import RIGHT, TAB, actions, docks, pixel, shown_font
from qt_wait import pause, wait_until


def scheme_button(window):
    action = window._commands["color_scheme"]
    (button,) = (
        item for item in window.title_bar.toolbar.items
        if getattr(item, "defaultAction", lambda: None)() is action
    )  # fmt: skip
    return button


@pytest.fixture
def popup(window):
    window.add_pane(TAB)
    QTest.mouseClick(scheme_button(window), Qt.MouseButton.LeftButton)
    popup = QApplication.activePopupWidget()
    assert isinstance(popup, SchemePopup) and popup.list.scheme() == ""
    return popup


def choose(popup, name):
    view = popup.list
    rows = (view.item(row) for row in range(view.count()))
    (item,) = (item for item in rows if item.data(Qt.ItemDataRole.UserRole) == name)
    view.scrollToItem(item)
    QTest.mouseClick(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualItemRect(item).center()
    )


def shown(window):
    """The schemes of the terminals and of the title bar."""
    def scheme(kind, color):
        return {n for n, s in COLOR_SCHEMES.items() if kind(s) == color}

    bar = pixel(window.title_bar, window.title_bar.width() // 2, 3)
    found = [scheme(lambda s: s["window"]["background"], bar)]
    for terminal in window.terminals():
        if terminal.isVisible():
            color = pixel(terminal, terminal.width() // 2, terminal.height() - 2)
            found.append(scheme(lambda s: s["background"], color))
    return set.intersection(*found)


def is_shown(window, name):
    return name in shown(window)


def is_closed():
    return QApplication.activePopupWidget() is None


def test_trying_and_keeping(window, popup):
    assert window.frameGeometry().contains(popup.geometry())
    other = window.manager.create_window()
    other.add_pane(TAB)
    other.resize(700, 400)
    for name in ("Dracula", "Solarized Light"):  # Stays open to try others.
        choose(popup, name)
        assert wait_until(lambda: is_shown(window, name)) and not is_closed()
        assert is_shown(other, "Campbell")
    popup.close()  # As with a click elsewhere.
    pause(30)
    assert is_closed() and is_shown(window, "Solarized Light")
    saved = load_session(window.manager._session_path)
    assert sorted(state.color_scheme for state in saved) == ["", "Solarized Light"]
    # Not one for the settings, which go on changing the others.
    assert settings.get("color_scheme", "") == "" and theme.colors() == theme.Colors.of("Campbell")
    settings.update({"color_scheme": "Nord"})
    window.manager.apply_settings()
    assert is_shown(window, "Solarized Light") and is_shown(other, "Nord")


def test_keys(window, popup):
    for _ in range(2):
        QTest.keyClick(popup.list, Qt.Key.Key_Down)
    QTest.keyClick(popup.list, Qt.Key.Key_Return)  # Before it is shown.
    pause(30)
    assert is_closed() and is_shown(window, "Abyss") and window.color_scheme == "Abyss"


def test_esc_goes_back(window, popup):
    choose(popup, "Dracula")
    assert wait_until(lambda: is_shown(window, "Dracula"))
    QTest.keyClick(popup.list, Qt.Key.Key_Escape)
    pause(150)
    assert is_closed() and is_shown(window, "Campbell") and window.color_scheme == ""


def test_back_to_that_from_the_settings(window, popup):
    choose(popup, "Dracula")
    choose(popup, "")
    popup.close()
    assert is_shown(window, "Campbell") and window.color_scheme == "" and not window.styleSheet()
    settings.update({"color_scheme": "Nord"})
    window.manager.apply_settings()
    assert is_shown(window, "Nord")


def button_color(widget, name):
    image = widget.findChild(QAbstractButton, name).icon().pixmap(48).toImage()
    return {image.pixelColor(x, y).name() for x in range(48) for y in range(48)}


def test_panes_added_and_moved_have_the_colors(window):
    window.add_pane(TAB)
    default_font = shown_font(window.title_bar._logo.menu())
    window.show_scheme("Solarized Light")
    dock = window.add_pane(RIGHT)
    pause(100)  # One is made in advance again.
    window.add_pane(RIGHT)
    pause(50)
    assert is_shown(window, "Solarized Light")
    assert theme.colors().icon != window.colors.icon
    assert window.colors.icon in button_color(dock.tabWidget(), "tabCloseButton")
    assert window.colors.icon in button_color(dock.dockAreaWidget().titleBar(), "tabsMenuButton")
    menu = window._create_tab_menu(dock.tabWidget())
    menu.adjustSize()
    assert pixel(menu, menu.width() // 2, 2) == window.colors.popup
    menu.close()
    assert shown_font(window.title_bar._logo.menu()) == default_font

    other = window.manager.create_window()
    window.move_pane(dock, other)
    other.show()
    pause(50)
    assert is_shown(other, "Campbell") and is_shown(window, "Solarized Light")
    assert theme.colors().icon in button_color(docks(other)[0].tabWidget(), "tabCloseButton")
    other.move_pane(docks(other)[0], window)
    pause(50)
    assert is_shown(window, "Solarized Light") and len(docks(window)) == 3


def test_scroll_bar_has_the_colors(window, popup):
    bar = popup.list.verticalScrollBar()
    assert wait_until(bar.isVisible)
    for name, is_light in (("Solarized Light", True), ("Dracula", False), ("", False)):
        choose(popup, name)
        popup._try()
        pause(30)
        # With what is behind it: from the end of the list to its other end.
        image, x = popup.grab().toImage(), popup.width() - bar.width() // 2
        found = [image.pixelColor(x, y).lightnessF() for y in range(10, popup.height() - 10)]
        background = QColor(window.colors.chrome).lightnessF()
        assert (background > 0.5) == is_light
        assert max(abs(value - background) for value in found) > 0.15, name


def test_saved_with_the_window(window, start):
    window.add_pane(TAB)
    window.add_pane(RIGHT)
    window.show_scheme("Dracula")
    second = window.manager.create_window()
    second.add_pane(TAB)
    second.show()
    window.manager.quit()
    first, second = start(restore=True).windows
    pause(50)
    assert is_shown(first, "Dracula") and is_shown(second, "Campbell")
    assert [state.color_scheme for state in first.manager.states()] == ["Dracula", ""]


def test_unknown_scheme_in_a_session(window):
    window.add_pane(TAB)
    saved = window_to_json(window.state({}))
    del saved["color_scheme"]  # From before there was one.
    assert window_from_json(saved).color_scheme == ""
    other = window.manager.create_window()
    other.restore(window_from_json(saved | {"color_scheme": "Gone"}))
    assert other.color_scheme == ""


def test_from_the_menu_without_the_button(window):
    button = scheme_button(window)
    window.manager.show_toolbar(["space"])
    assert "Color scheme..." in actions(window.title_bar._logo.menu())
    window._commands["color_scheme"].trigger()
    popup = QApplication.activePopupWidget()
    logo = window.title_bar._logo
    assert abs(popup.x() - logo.mapToGlobal(logo.rect().topLeft()).x()) < 5
    popup.close()
    assert button is not None and window.color_scheme == ""


def icon_colors(icon):
    image = icon.pixmap(48).toImage()
    return {image.pixelColor(x, y).name() for x in range(48) for y in range(48)}


def test_icons_have_the_colors_of_the_scheme():
    for scheme in ("Campbell", "Solarized Light"):
        shown = theme.Colors.of(scheme)
        for name in ("app", "color-scheme"):
            colors = icon_colors(theme.icon(name, shown))
            assert {shown.accent, shown.text, shown.muted} <= colors
        assert icon_colors(theme.icon("shell-cmd", shown)) == icon_colors(theme.icon("shell-cmd"))
    assert QSize(256, 256) in theme.app_icon().availableSizes()


def test_trying_schemes_takes_little_memory():
    """Every one has icons of its own: once there were almost 20 MB for each."""
    before = private_bytes()
    for scheme in COLOR_SCHEMES:
        for name in ("app", "settings", "shield", "close", "tab-close", "minimize"):
            theme.icon(name, theme.Colors.of(scheme))
    assert private_bytes() - before < 80e6


def private_bytes():
    """The memory that only this process uses."""
    kernel32 = ctypes.WinDLL("kernel32")
    counters = (ctypes.c_size_t * 10)()  # The size of the structure is the first field.
    counters[0] = size = ctypes.sizeof(counters)
    process = wintypes.HANDLE(-1)  # The current one.
    assert kernel32.K32GetProcessMemoryInfo(process, counters, size)
    return counters[9]


def test_window_buttons_have_the_colors(window):
    window.show_scheme("Solarized Light")
    bar, color = window.title_bar, window.colors.icon
    assert color != theme.colors().icon
    for is_maximized in (False, True):
        if is_maximized:
            bar.toggle_maximized()
        assert wait_until(lambda: window.isMaximized() == is_maximized)
        for button in (bar._minimize, bar.maximize_button, bar._close):
            assert color in icon_colors(button.icon())
    shield = theme.icon("shield", window.colors).pixmap(16).toImage()
    assert bar._shield.pixmap().toImage() == shield != theme.icon("shield").pixmap(16).toImage()


def has_dark_caption(floating):
    value = wintypes.DWORD()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(int(floating.winId())), native_frame.DWMWA_USE_IMMERSIVE_DARK_MODE,
        ctypes.byref(value), 4,
    )  # fmt: skip
    return bool(value.value)


def test_native_title_bars_of_detached_panes_stay_readable(window):
    window.add_pane(TAB)
    dock = window.add_pane(RIGHT)
    dock.setFloating()
    floating = dock.floatingDockContainer()
    assert wait_until(lambda: has_dark_caption(floating))
    window.show_scheme("Solarized Light")
    assert not has_dark_caption(floating)
    # Qt changes all windows when the others turn light and dark again.
    for scheme in ("GitHub Light", "Nord"):
        settings.update({"color_scheme": scheme})
        window.manager.apply_settings()
        pause(50)
        assert not has_dark_caption(floating), scheme
    assert window.dock_manager.styleSheet() == theme.dock_style(
        window.appearance.tabs, window.colors
    )
    window.show_scheme("")
    assert has_dark_caption(floating)


def test_reopening_as_administrator_keeps_it(window, start, monkeypatch):
    requests = []
    monkeypatch.setattr(elevation, "is_admin", lambda: False)
    monkeypatch.setattr(elevation, "start", lambda request, _parent: requests.append(request))
    window.add_pane(TAB)
    window.show_scheme("Dracula")
    window.manager.reopen_elevated(window)
    (request,) = requests
    # As it gets to the other process.
    (state,) = elevation.from_arguments(elevation.to_arguments(request)).windows
    other = start(is_elevated=True).create_window()
    other.restore(state)
    other.show()
    pause(50)
    assert is_shown(other, "Dracula")
