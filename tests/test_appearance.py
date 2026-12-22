"""Font, colors and cursor: the settings behind them, and their page."""

import json
import re

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from roomterm import settings, theme
from roomterm.appearance import (
    COLOR_SCHEMES,
    Appearance,
    load_appearance,
    monospaced_families,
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


def evaluate(view, script):
    results = []
    view.page().runJavaScript(script, 0, results.append)
    assert wait_until(lambda: results)
    return results[0]


def shown(view):
    """The background, font size and cursor xterm.js uses; "" while it loads."""
    return evaluate(view, """(() => {
      if (!window.roomterm) return "";
      const { theme, fontSize, cursorStyle, cursorBlink } = roomterm.term.options;
      return [theme.background, fontSize, cursorStyle, cursorBlink].join(" ");
    })()""")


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
    chosen = Appearance("Consolas", 15, "Nord", "bar", False)
    settings.update(chosen.to_settings())
    assert load_appearance() == chosen
    settings.update({
        "font_family": 3, "font_size": 900, "color_scheme": "Gone",
        "cursor_style": "star", "cursor_blink": "no",
    })  # fmt: skip
    assert load_appearance() == Appearance(font_size=48)


def test_font_list_has_no_duplicates_or_bitmap_fonts():
    families = monospaced_families()
    assert "Consolas" in families
    assert "Segoe UI" not in families
    assert not {"Terminal", "FixedSys"} & set(families)
    assert not ("MS Gothic" in families and "\uff2d\uff33 \u30b4\u30b7\u30c3\u30af" in families)


def test_page_previews_and_ok_applies_to_open_panes(window):
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    default = "#0c0c0c 16 block true"
    assert wait_until(lambda: shown(terminal) == default)

    dialog = SettingsDialog(window, window.manager.profiles)
    page = dialog.pages[1]
    assert page.appearance() == Appearance()
    assert wait_until(lambda: shown(page.preview) == default)
    choose_scheme(page, "Solarized Light")
    page.font_size.setValue(15)
    page.cursor_style.setCurrentText("Underline")
    page.cursor_blink.setChecked(False)
    changed = "#fdf6e3 20 underline false"
    assert wait_until(lambda: shown(page.preview) == changed)
    assert shown(terminal) == default

    dialog.accept()
    window.manager.apply_settings()
    assert wait_until(lambda: shown(terminal) == changed)
    new = window.add_pane(ads.RightDockWidgetArea).widget()
    assert wait_until(lambda: shown(new) == changed)


def test_missing_font_stays_chosen(window, settings_file):
    settings.update({"font_family": "Not Installed"})
    dialog = SettingsDialog(window, window.manager.profiles)
    assert dialog.pages[1].font_family.currentText() == "Not Installed"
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
        assert window.dock_manager.styleSheet() == theme.dock_style()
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
        for index, view in enumerate(
            (dialog.sidebar, dialog.pages[1].schemes, dialog.pages[2].toolbar)
        ):
            dialog.sidebar.setCurrentRow(index)
            pause(50)
            rows = [view.visualItemRect(view.item(row)) for row in range(view.count())]
            assert all(a.bottom() < b.top() for a, b in zip(rows, rows[1:])), (name, index)
        dialog.reject()


def test_idle_terminal_is_drawn_again_after_a_change(window):
    """What is drawn right at the change does not always reach the screen."""
    settings.update({"cursor_blink": False})  # It would draw by itself.
    window.manager.apply_settings()
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    assert wait_until(lambda: shown(terminal).endswith("false"))
    pause(1500)  # For the prompt.
    evaluate(terminal, """(() => {
      window.draws = [];
      roomterm.term.onRender(() => draws.push(performance.now()));
      return true;
    })()""")
    settings.update({"color_scheme": "Nord"})
    window.manager.apply_settings()
    pause(600)
    assert evaluate(terminal, "draws.length > 1 && draws.at(-1) - draws[0] > 50")
