"""Font, colors and cursor: the settings behind them, and their page."""

import json
import re
import subprocess
import sys

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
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
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.settings_dialog import SettingsDialog
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["cmd.exe"])
OTHER = ShellProfile("Other", ["cmd.exe"])


@pytest.fixture
def window():
    window = WindowManager(ProfileSet([SHELL, OTHER], SHELL)).create_window()
    window.show()
    yield window
    window.close()
    pause(200)


def shown(view):
    """The background that is drawn, and the font size and the cursor in use."""
    background = view.grab().toImage().pixelColor(view.width() // 2, view.height() - 2)
    size = view._faces[0].pixel_size * 72 / 96 / view.devicePixelRatioF()
    cursor = view.terminal.cursor
    return f"{background.name()} {size:g} {cursor.style} {cursor.is_blinking}"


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


def test_font_list_has_no_duplicates_or_bitmap_fonts():
    families = monospaced_families()
    assert "Consolas" in families
    assert "Segoe UI" not in families
    assert not {"Terminal", "FixedSys"} & set(families)
    assert not ("MS Gothic" in families and "\uff2d\uff33 \u30b4\u30b7\u30c3\u30af" in families)


def test_page_previews_and_ok_applies_to_open_panes(window):
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    default = "#0c0c0c 12 block True"
    assert wait_until(lambda: shown(terminal) == default)

    dialog = SettingsDialog(window, window.manager.profiles)
    dialog.show()
    dialog.sidebar.setCurrentRow(2)
    look, page = dialog.pages[1:3]
    assert dialog.appearance() == Appearance()
    assert wait_until(lambda: shown(page.preview) == default)
    choose_scheme(look, "Solarized Light")
    page.font_size.setValue(15)
    page.antialiasing.setCurrentText("ClearType")
    page.cursor_style.setCurrentText("Underline")
    page.cursor_blink.setChecked(False)
    changed = "#fdf6e3 15 underline False"
    assert wait_until(lambda: shown(page.preview) == changed)
    assert shown(terminal) == default
    dialog.sidebar.setCurrentRow(1)
    assert wait_until(lambda: shown(look.preview) == changed)

    dialog.accept()
    window.manager.apply_settings()
    assert wait_until(lambda: shown(terminal) == changed)
    assert load_appearance().antialiasing == "cleartype"
    new = window.add_pane(ads.RightDockWidgetArea).widget()
    assert wait_until(lambda: shown(new) == changed)


def test_missing_font_stays_chosen(window, settings_file):
    settings.update({"font_family": "Not Installed"})
    dialog = SettingsDialog(window, window.manager.profiles)
    assert dialog.pages[2].font_family.currentText() == "Not Installed"
    dialog.accept()
    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved["font_family"] == "Not Installed"


def test_scheme_colors_the_whole_window(window):
    window.add_pane(ads.CenterDockWidgetArea)
    # Light and dark in turn: the docking library must not restore its own style.
    for name in ("Catppuccin Latte", "Nord", "GitHub Light", "Campbell"):
        settings.update({"color_scheme": name})
        window.manager.apply_settings()
        pause(150)
        chrome = COLOR_SCHEMES[name]["window"]["background"]
        assert theme.colors().chrome == chrome
        assert window.dock_manager.styleSheet() == theme.dock_style(TabStyle())
        for widget in (window.title_bar, window.dock_manager.openedDockAreas()[0].titleBar()):
            image = widget.grab().toImage()
            assert image.pixelColor(image.width() // 2, 4).name() == chrome


def test_schemes_are_tried_on_the_window_until_canceled(window):
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    assert wait_until(lambda: shown(terminal))
    seen = []

    def try_nord():
        dialog = QApplication.activeModalWidget()
        choose_scheme(dialog.pages[1], "Nord")
        wait_until(lambda: theme.colors() == theme.Colors.of("Nord"))
        wait_until(lambda: shown(terminal).startswith("#2e3440"))
        seen.append((theme.colors().terminal, shown(terminal).split()[0]))
        dialog.reject()

    QTimer.singleShot(300, try_nord)
    window.open_settings()
    assert seen == [("#2e3440", "#2e3440")]
    assert theme.colors() == theme.Colors.of("Campbell")
    assert wait_until(lambda: shown(terminal).startswith("#0c0c0c"))
    assert load_appearance() == Appearance()


def test_rows_of_the_settings_lists_do_not_overlap(window):
    for name in ("Campbell", "Catppuccin Latte"):
        settings.update({"color_scheme": name})
        window.manager.apply_settings()
        dialog = SettingsDialog(window, window.manager.profiles)
        dialog.show()
        for index, view in (
            (0, dialog.sidebar), (1, dialog.pages[1].schemes), (3, dialog.pages[3].toolbar),
        ):  # fmt: skip
            dialog.sidebar.setCurrentRow(index)
            pause(50)
            rows = [view.visualItemRect(view.item(row)) for row in range(view.count())]
            assert all(a.bottom() < b.top() for a, b in zip(rows, rows[1:])), (name, index)
        dialog.reject()


def tab_font(dock):
    """What the tab is really shown in."""
    label = dock.tabWidget().findChild(QLabel)
    label.ensurePolished()
    font = QFontInfo(label.font())
    return font.family(), round(font.pointSizeF())


def test_fonts_offered_for_tabs():
    families = text_families()
    assert {"Consolas", "Segoe UI"} <= set(families)
    assert not {"Wingdings", "Webdings", "Marlett"} & set(families)


def test_tab_style_is_tried_until_canceled_and_then_kept(window):
    first = window.add_pane(ads.CenterDockWidgetArea)
    default = tab_font(first)
    assert default[0].startswith("Segoe UI") and default[1] == 9
    tab = first.tabWidget()
    assert wait_until(lambda: tab.height() == 32)
    seen = []

    def choose(answer):
        dialog = QApplication.activeModalWidget()
        page = dialog.pages[1]
        page.tab_font_family.setCurrentText("Georgia")
        page.tab_font_size.setValue(14)
        page.tab_height.setValue(44)
        page.close_button.setCurrentIndex(2)
        wait_until(lambda: tab.height() == 44)
        seen.append((tab_font(first), tab.height(), close_button_is_seen(first)))
        getattr(dialog, answer)()

    QTimer.singleShot(300, lambda: choose("reject"))
    window.open_settings()
    assert seen == [(("Georgia", 14), 44, False)]
    assert wait_until(lambda: tab.height() == 32)
    assert tab_font(first) == default and close_button_is_seen(first)

    QTimer.singleShot(300, lambda: choose("accept"))
    window.open_settings()
    second = window.add_pane(ads.CenterDockWidgetArea)
    pause(100)
    for dock in (first, second):
        assert tab_font(dock) == ("Georgia", 14) and dock.tabWidget().height() == 44
        assert not close_button_is_seen(dock)
    # Only the tabs change.
    assert QFontInfo(QApplication.font()).family() == default[0]


def shown_font(widget):
    widget.ensurePolished()
    font = QFontInfo(widget.font())
    return font.family(), round(font.pointSizeF())


def test_interface_font_is_tried_until_canceled_and_then_kept(window):
    terminal = window.add_pane(ads.CenterDockWidgetArea)
    menu = window.title_bar._logo.menu()
    default = shown_font(menu)
    assert default[0].startswith("Segoe UI") and default[1] == 9
    before = shown(terminal.widget())
    seen = []

    def choose(answer):
        dialog = QApplication.activeModalWidget()
        dialog.sidebar.setCurrentRow(1)
        page = dialog.pages[1]
        page.ui_font_family.setCurrentText("Georgia")
        page.ui_font_size.setValue(16)
        wait_until(lambda: shown_font(menu) == ("Georgia", 16))
        pause(50)
        seen.append((shown_font(menu), shown_font(page.ui_font_family), tab_font(terminal)))
        for box in (page.ui_font_size, page.tab_font_size, page.tab_height):
            text = box.lineEdit().fontMetrics().horizontalAdvance(box.text())
            assert text < box.lineEdit().width()
        titles = [dialog.sidebar.visualItemRect(dialog.sidebar.item(n)) for n in range(5)]
        width = dialog.sidebar.fontMetrics().horizontalAdvance("Appearance")
        assert min(title.width() for title in titles) > width
        getattr(dialog, answer)()

    QTimer.singleShot(300, lambda: choose("reject"))
    window.open_settings()
    # The tabs follow the family, but have a size of their own.
    assert seen == [(("Georgia", 16), ("Georgia", 16), ("Georgia", 9))]
    assert shown_font(menu) == default and tab_font(terminal) == default

    QTimer.singleShot(300, lambda: choose("accept"))
    window.open_settings()
    assert shown_font(menu) == ("Georgia", 16) and tab_font(terminal) == ("Georgia", 9)
    assert shown(terminal.widget()) == before

    settings.update({"tab_font_family": "Consolas"})
    window.manager.apply_settings()
    assert tab_font(terminal) == ("Consolas", 9)
    settings.update({"ui_font_family": "Not Installed"})
    window.manager.apply_settings()
    assert shown_font(menu) == (default[0], 16)
    dialog = SettingsDialog(window, window.manager.profiles)
    assert dialog.appearance().ui_font_family == "Not Installed"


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
    first = window.add_pane(ads.CenterDockWidgetArea)
    pause(100)
    width = first.tabWidget().width()
    settings.update({"tab_close_button": "hover"})
    window.manager.apply_settings()
    second = window.add_pane(ads.CenterDockWidgetArea)
    pause(100)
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


def test_missing_tab_font_stays_chosen_and_falls_back(window):
    name = 'Not "Installed" \\\\ {}'
    settings.update({"tab_font_family": name})
    window.manager.apply_settings()
    assert tab_font(window.add_pane(ads.CenterDockWidgetArea))[0].startswith("Segoe UI")
    dialog = SettingsDialog(window, window.manager.profiles)
    dialog.accept()
    assert load_appearance().tabs.font_family == name
