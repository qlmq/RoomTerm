"""Font, colors and cursor of the terminals, and the look of the tabs and of the rest of
the interface, as chosen in the settings.

The color schemes are in color_schemes.json: background, text, selection and "window"
colors as in each scheme's editor theme, and the 16 ANSI colors from its own terminal
colors. Where a scheme has none (Fluent and some of VS Code's themes) they are VS Code's
defaults. Window colors too close to the terminal or too faint to read are adjusted.
Licenses and sources are in docs/THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtGui import QColor, QFont, QFontDatabase, QRawFont

from roomterm import settings
from roomterm.i18n import tr

FONT_FAMILY = "font_family"
FONT_SIZE = "font_size"  # In points.
ANTIALIASING = "antialiasing"
COLOR_SCHEME = "color_scheme"
CURSOR_STYLE = "cursor_style"
CURSOR_BLINK = "cursor_blink"
UI_FONT_FAMILY = "ui_font_family"  # Empty for the default.
UI_FONT_SIZE = "ui_font_size"  # In points.
TAB_FONT_FAMILY = "tab_font_family"  # Empty for that of the interface.
TAB_FONT_SIZE = "tab_font_size"  # In points.
TAB_HEIGHT = "tab_height"  # In pixels.
TAB_CLOSE_BUTTON = "tab_close_button"
TAB_POSITION = "tab_position"
TAB_LIST = "tab_list"  # Whether it is shown.
PANE_OUTLINE = "pane_outline"  # Around the pane in use.

MIN_FONT_SIZE, MAX_FONT_SIZE = 6, 48
MAX_UI_FONT_SIZE = 16
MAX_TAB_FONT_SIZE = 24
MIN_TAB_HEIGHT, MAX_TAB_HEIGHT = 22, 60  # The close button needs 22.
CLOSE_BUTTON_MODES = ("always", "hover", "never")
TAB_POSITIONS = ("top", "bottom", "none")
ANTIALIASING_MODES = ("grayscale", "cleartype")
CURSOR_STYLES = ("block", "bar", "underline")

# Used for what the chosen font lacks, such as Japanese, or if it is not installed.
_FALLBACK_FONTS = ("Cascadia Mono", "Consolas", "BIZ UDGothic", "MS Gothic")

# By name: background, foreground, cursor, selection, ansi (colors 0 to 15), and
# window: background, text, muted, border and accent for everything else.
COLOR_SCHEMES: dict[str, dict[str, Any]] = json.loads(
    Path(__file__).with_name("color_schemes.json").read_text(encoding="utf-8")
)


@dataclass(frozen=True)
class TabStyle:
    font_family: str = ""
    font_size: int = 9
    height: int = 32  # Tabs get higher if the font needs it.
    close_button: str = "always"
    position: str = "top"  # Of the terminal. Panes can have another one.
    has_list: bool = False  # Of all panes, at the side of the window.

    def to_settings(self) -> dict[str, Any]:
        return {
            TAB_FONT_FAMILY: self.font_family,
            TAB_FONT_SIZE: self.font_size,
            TAB_HEIGHT: self.height,
            TAB_CLOSE_BUTTON: self.close_button,
            TAB_POSITION: self.position,
            TAB_LIST: self.has_list,
        }


@dataclass(frozen=True)
class Appearance:
    font_family: str = "Cascadia Mono"
    font_size: int = 12
    antialiasing: str = "grayscale"  # As in Windows Terminal.
    color_scheme: str = "Campbell"
    cursor_style: str = "block"
    cursor_blink: bool = True
    tabs: TabStyle = TabStyle()
    ui_font_family: str = ""  # Of menus, dialogs and so on.
    ui_font_size: int = 9
    has_outline: bool = True  # Around the pane in use, if several are in view.

    def to_settings(self) -> dict[str, Any]:
        return {
            FONT_FAMILY: self.font_family,
            FONT_SIZE: self.font_size,
            ANTIALIASING: self.antialiasing,
            COLOR_SCHEME: self.color_scheme,
            CURSOR_STYLE: self.cursor_style,
            CURSOR_BLINK: self.cursor_blink,
            UI_FONT_FAMILY: self.ui_font_family,
            UI_FONT_SIZE: self.ui_font_size,
            PANE_OUTLINE: self.has_outline,
            **self.tabs.to_settings(),
        }

    @property
    def font_families(self) -> list[str]:
        """The chosen font, and those for the characters it lacks."""
        return list(dict.fromkeys((self.font_family, *_FALLBACK_FONTS)))


def tab_positions() -> dict[str, str]:
    """What `TAB_POSITIONS` are called."""
    return {"top": tr("Top"), "bottom": tr("Bottom"), "none": tr("Hidden")}


def load_appearance() -> Appearance:
    default = Appearance()
    size = settings.get(FONT_SIZE, default.font_size)
    antialiasing = settings.get(ANTIALIASING, default.antialiasing)
    scheme = settings.get(COLOR_SCHEME, default.color_scheme)
    cursor = settings.get(CURSOR_STYLE, default.cursor_style)
    ui_size = settings.get(UI_FONT_SIZE, default.ui_font_size)
    return Appearance(
        font_family=settings.get(FONT_FAMILY, "") or default.font_family,
        font_size=min(max(size, MIN_FONT_SIZE), MAX_FONT_SIZE),
        antialiasing=(
            antialiasing if antialiasing in ANTIALIASING_MODES else default.antialiasing
        ),
        color_scheme=scheme if scheme in COLOR_SCHEMES else default.color_scheme,
        cursor_style=cursor if cursor in CURSOR_STYLES else default.cursor_style,
        cursor_blink=settings.get(CURSOR_BLINK, default.cursor_blink),
        tabs=_load_tab_style(),
        ui_font_family=settings.get(UI_FONT_FAMILY, default.ui_font_family),
        ui_font_size=min(max(ui_size, MIN_FONT_SIZE), MAX_UI_FONT_SIZE),
        has_outline=settings.get(PANE_OUTLINE, default.has_outline),
    )


def _load_tab_style() -> TabStyle:
    default = TabStyle()
    size = settings.get(TAB_FONT_SIZE, default.font_size)
    height = settings.get(TAB_HEIGHT, default.height)
    close_button = settings.get(TAB_CLOSE_BUTTON, default.close_button)
    position = settings.get(TAB_POSITION, default.position)
    return TabStyle(
        font_family=settings.get(TAB_FONT_FAMILY, default.font_family),
        font_size=min(max(size, MIN_FONT_SIZE), MAX_TAB_FONT_SIZE),
        height=min(max(height, MIN_TAB_HEIGHT), MAX_TAB_HEIGHT),
        close_button=(
            close_button if close_button in CLOSE_BUTTON_MODES else default.close_button
        ),
        position=position if position in TAB_POSITIONS else default.position,
        has_list=settings.get(TAB_LIST, default.has_list),
    )


def is_dark(scheme: str) -> bool:
    return QColor(COLOR_SCHEMES[scheme]["background"]).lightnessF() < 0.5


def monospaced_families() -> list[str]:
    """Fixed-width fonts, without bitmap fonts, which have few sizes."""
    return _scalable_families(QFontDatabase.isFixedPitch)


def text_families() -> list[str]:
    """All fonts with letters, which leaves out those with symbols only."""
    latin = QFontDatabase.WritingSystem.Latin
    return _scalable_families(lambda name: latin in QFontDatabase.writingSystems(name))


def _scalable_families(is_wanted: Callable[[str], bool]) -> list[str]:
    names = [
        name
        for name in QFontDatabase.families()
        if is_wanted(name)
        and QFontDatabase.isSmoothlyScalable(name)
        and not QFontDatabase.isPrivateFamily(name)
    ]
    # Japanese fonts are listed under their English and their Japanese name.
    found: dict[Any, str] = {}
    for name in sorted(names, key=lambda name: (not name.isascii(), name.lower())):
        font = QRawFont.fromFont(QFont(name))
        found.setdefault((font.fontTable("name").data(), font.weight()), name)
    return sorted(found.values(), key=str.lower)
