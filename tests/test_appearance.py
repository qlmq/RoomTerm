"""Fonts, colors, tabs and cursor: the settings behind them, and their pages."""

import re
import subprocess
import sys

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QFontInfo
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from roomterm import settings, theme
from roomterm.appearance import (
    COLOR_SCHEMES,
    Appearance,
    TabStyle,
    load_appearance,
    monospaced_families,
    text_families,
)
from roomterm.settings_dialog import SettingsDialog
from common import RIGHT, TAB, in_dialog, pixel
from qt_wait import pause, wait_until


def shown(view):
    """The background that is drawn, and the font size and the cursor in use."""
    size = view._faces[0].pixel_size * 72 / 96 / view.devicePixelRatioF()
    cursor = view.terminal.cursor
    background = pixel(view, view.width() // 2, view.height() - 2)
    return f"{background} {size:g} {cursor.style} {cursor.is_blinking}"


def choose_scheme(page, name):
    (row,) = (
        row
        for row in range(page.schemes.count())
        if page.schemes.item(row).data(Qt.ItemDataRole.UserRole) == name
    )
    page.schemes.setCurrentRow(row)


def test_every_scheme_is_complete():
    assert len(COLOR_SCHEMES) == 60
    for name, scheme in COLOR_SCHEMES.items():
        colors = [scheme[k] for k in ("background", "foreground", "cursor", "selection")]
        assert len(scheme["ansi"]) == 16, name
        window = scheme["window"]
        assert set(window) == {"background", "text", "muted", "border", "accent"}, name
        for color in [*colors, *scheme["ansi"], *window.values()]:
            assert re.fullmatch("#[0-9a-f]{6}", color), name


def test_saved_values_are_checked():
    assert load_appearance() == Appearance()
    tabs = TabStyle("Georgia", 11, 40, "hover")
    chosen = Appearance("Consolas", 15, "cleartype", "Nord", "bar", False, tabs, "Georgia", 12)
    settings.update(chosen.to_settings())
    assert load_appearance() == chosen
    settings.update({
        "font_family": 3, "font_size": 900, "antialiasing": "rainbow", "color_scheme": "Gone",
        "cursor_style": "star", "cursor_blink": "no",
        "tab_font_family": 3, "tab_font_size": 900, "tab_height": 1,
        "tab_close_button": "sometimes", "ui_font_family": 3, "ui_font_size": 900,
    })  # fmt: skip
    tabs = TabStyle("", 24, 22, "always")
    assert load_appearance() == Appearance(font_size=48, tabs=tabs, ui_font_size=16)


def test_fonts_offered():
    families = monospaced_families()
    assert "Consolas" in families
    assert not {"Segoe UI", "Terminal", "FixedSys"} & set(families)
    # Not under both of its names.
    assert not ("MS Gothic" in families and "\uff2d\uff33 \u30b4\u30b7\u30c3\u30af" in families)
    families = text_families()
    assert {"Consolas", "Segoe UI"} <= set(families)
    assert not {"Wingdings", "Webdings", "Marlett"} & set(families)


def test_page_previews_and_ok_applies_to_open_panes(window):
    terminal = window.add_pane(TAB).widget()
    default = "#0c0c0c 12 block True"
    assert wait_until(lambda: shown(terminal) == default)

    dialog = SettingsDialog(window, window.manager.profiles)
    dialog.show()
    dialog.sidebar.setCurrentRow(1)
    page = dialog.pages[1]
    assert page.chosen() == Appearance()
    assert wait_until(lambda: shown(page.preview) == default)
    tried = []
    dialog.style_chosen.connect(tried.append)
    page.font_size.setValue(15)
    page.antialiasing.setCurrentText("ClearType")
    page.cursor_style.setCurrentText("Underline")
    page.cursor_blink.setChecked(False)
    assert wait_until(lambda: shown(page.preview) == "#0c0c0c 15 underline False")
    pause(150)
    assert tried == []  # What is only in the panes waits for OK.
    choose_scheme(page, "Solarized Light")
    changed = "#fdf6e3 15 underline False"
    assert wait_until(lambda: shown(page.preview) == changed)
    assert wait_until(lambda: tried)
    assert tried == [Appearance(color_scheme="Solarized Light")]
    assert shown(terminal) == default

    dialog.accept()
    window.manager.apply_settings()
    assert wait_until(lambda: shown(terminal) == changed)
    assert load_appearance().antialiasing == "cleartype"
    new = window.add_pane(RIGHT).widget()
    assert wait_until(lambda: shown(new) == changed)


def test_missing_fonts_stay_chosen_and_fall_back(window):
    name = 'Not "Installed" \\\\ {}'
    settings.update({"font_family": name, "tab_font_family": name, "ui_font_family": name})
    window.manager.apply_settings()
    for font in tab_font(window.add_pane(TAB)), shown_font(window.title_bar._logo.menu()):
        assert font[0].startswith("Segoe UI")
    dialog = SettingsDialog(window, window.manager.profiles)
    assert dialog.pages[1].font_family.currentText() == name
    dialog.accept()
    saved = load_appearance()
    assert saved.font_family == saved.tabs.font_family == saved.ui_font_family == name


def test_scheme_colors_the_whole_window(window):
    window.add_pane(TAB)
    # Light and dark in turn: the docking library must not restore its own style.
    for name in ("Catppuccin Latte", "Nord"):
        settings.update({"color_scheme": name})
        window.manager.apply_settings()
        pause(100)
        chrome = COLOR_SCHEMES[name]["window"]["background"]
        assert theme.colors().chrome == chrome
        assert window.dock_manager.styleSheet() == theme.dock_style(TabStyle())
        for widget in (window.title_bar, window.dock_manager.openedDockAreas()[0].titleBar()):
            assert pixel(widget, widget.width() // 2, 4) == chrome


def test_rows_of_the_settings_lists_do_not_overlap(window):
    dialog = SettingsDialog(window, window.manager.profiles)
    dialog.show()
    for index, view in (
        (0, dialog.sidebar), (1, dialog.pages[1].schemes), (2, dialog.pages[2].others),
    ):  # fmt: skip
        dialog.sidebar.setCurrentRow(index)
        pause(20)
        rows = [view.visualItemRect(view.item(row)) for row in range(view.count())]
        assert all(a.bottom() < b.top() for a, b in zip(rows, rows[1:])), index


def shown_font(widget):
    """What the widget is really shown in."""
    widget.ensurePolished()
    font = QFontInfo(widget.font())
    return font.family(), round(font.pointSizeF())


def tab_font(dock):
    return shown_font(dock.tabWidget().findChild(QLabel))


def look(window):
    """What can be tried on a window: the font of the interface, that of the first tab, its
    height, whether it has a close button, and the background of the terminal."""
    dock = window.dock_manager.findDockWidget("pane-1")
    return (
        shown_font(window.title_bar._logo.menu()), tab_font(dock), dock.tabWidget().height(),
        close_button_is_seen(dock), shown(dock.widget()).split()[0],
    )  # fmt: skip


def test_choices_are_tried_on_the_window_until_canceled_and_then_kept(window):
    terminal = window.add_pane(TAB).widget()
    assert wait_until(lambda: look(window)[2:] == (32, True, "#0c0c0c"))
    default, in_terminal = look(window), shown(terminal)
    family = default[0][0]
    assert family.startswith("Segoe UI") and default[:2] == ((family, 9), (family, 9))
    tried = []

    def choose(answer, dialog):
        dialog.sidebar.setCurrentRow(1)
        page = dialog.pages[1]
        choose_scheme(page, "Nord")
        page.ui_font_family.setCurrentText("Georgia")
        page.ui_font_size.setValue(16)
        page.tab_font_size.setValue(14)
        page.tab_height.setValue(44)
        page.close_button.setCurrentIndex(2)
        # The tabs follow the family, but have a size of their own.
        chosen = ("Georgia", 16), ("Georgia", 14), 44, False, "#2e3440"
        tried.append(wait_until(lambda: look(window) == chosen, 5))
        tried.append(shown_font(page.ui_font_family) == ("Georgia", 16))
        # There is room for the larger letters.
        for box in (page.ui_font_size, page.tab_font_size, page.tab_height):
            edit = box.lineEdit()
            tried.append(wait_until(
                lambda: edit.fontMetrics().horizontalAdvance(edit.text()) < edit.width(), 5
            ))  # fmt: skip
        entries = [dialog.sidebar.item(row) for row in range(dialog.sidebar.count())]
        width = min(dialog.sidebar.visualItemRect(entry).width() for entry in entries)
        tried.append(width > dialog.sidebar.fontMetrics().horizontalAdvance("Appearance"))
        getattr(dialog, answer)()

    in_dialog(lambda dialog: choose("reject", dialog))
    window.open_settings()
    assert tried == [True] * 6
    assert wait_until(lambda: look(window) == default)
    assert theme.colors() == theme.Colors.of("Campbell") and load_appearance() == Appearance()

    in_dialog(lambda dialog: choose("accept", dialog))
    window.open_settings()
    assert tried == [True] * 12
    second = window.add_pane(TAB)
    assert wait_until(lambda: look(window)[:4] == (("Georgia", 16), ("Georgia", 14), 44, False))
    assert tab_font(second) == ("Georgia", 14) and second.tabWidget().height() == 44
    assert not close_button_is_seen(second)
    # The font of the terminal is another one.
    assert shown(terminal).split()[1:] == in_terminal.split()[1:]

    settings.update({"tab_font_family": "Consolas"})
    window.manager.apply_settings()
    assert tab_font(second) == ("Consolas", 14)


FONTS_AT_START = """
from PySide6.QtWidgets import QApplication
from roomterm import theme
from roomterm.appearance import Appearance
app = QApplication([])
theme.apply(app, Appearance(ui_font_family="Georgia", ui_font_size=13))
for name in ("QMenu", "QAbstractItemView", "QMessageBox", "QTipLabel", "QLabel"):
    print(app.font(name).family(), app.font(name).pointSize())
"""


def test_interface_font_is_used_by_all_widgets_from_the_start():
    # In a process of its own: only the first style sheet of an application matters.
    done = subprocess.run([sys.executable, "-c", FONTS_AT_START], capture_output=True, text=True)
    assert done.stdout.splitlines() == ["Georgia 13"] * 5


def close_button_is_seen(dock):
    """Whether anything is drawn where the button is, or would be."""
    tab = dock.tabWidget()
    button = tab.findChild(QAbstractButton, "tabCloseButton")
    if not button.isVisibleTo(tab):
        return False
    image = tab.grab(button.geometry()).toImage()
    middle = range(image.width() // 4, image.width() * 3 // 4)
    colors = {image.pixel(x, y) for x in middle for y in range(image.height())}
    return len(colors) > 1


def hover(tab, is_over):
    if is_over:
        point = QPointF(5, 5)
        event = QEnterEvent(point, point, QPointF(tab.mapToGlobal(QPoint(5, 5))))
    else:
        event = QEvent(QEvent.Type.Leave)
    QApplication.sendEvent(tab, event)


def test_close_button_under_the_mouse_pointer(window):
    first = window.add_pane(TAB)
    pause(20)
    width = first.tabWidget().width()
    settings.update({"tab_close_button": "hover"})
    window.manager.apply_settings()
    second = window.add_pane(TAB)
    pause(20)
    for dock in (first, second):
        hover(dock.tabWidget(), False)
        assert not close_button_is_seen(dock)
        hover(dock.tabWidget(), True)
        assert close_button_is_seen(dock)
    hover(first.tabWidget(), False)
    assert not close_button_is_seen(first) and close_button_is_seen(second)
    assert first.tabWidget().width() == width  # The tabs do not move.
    first.setAsCurrentTab()
    assert not close_button_is_seen(first)

    settings.update({"tab_close_button": "always"})
    window.manager.apply_settings()
    assert close_button_is_seen(first) and close_button_is_seen(second)
