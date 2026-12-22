"""Font, colors and cursor of the terminals, as chosen in the settings.

The color schemes are in color_schemes.json: background, text, selection and "window"
colors as in each scheme's editor theme, and the 16 ANSI colors from its own terminal
colors. Where a scheme has none (Fluent and some of VS Code's themes) they are VS Code's
defaults.
Window colors too close to the terminal or too faint to read are adjusted. Licenses and sources are in
docs/THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtGui import QColor, QFont, QFontDatabase, QRawFont

from roomterm import settings

FONT_FAMILY = "font_family"
FONT_SIZE = "font_size"  # In points.
COLOR_SCHEME = "color_scheme"
CURSOR_STYLE = "cursor_style"
CURSOR_BLINK = "cursor_blink"

MIN_FONT_SIZE, MAX_FONT_SIZE = 6, 48
CURSOR_STYLES = ("block", "bar", "underline")  # xterm.js names.

# Used for what the chosen font lacks, such as Japanese, or if it is not installed.
_FALLBACK_FONTS = ("Cascadia Mono", "Consolas", "BIZ UDGothic", "MS Gothic")

# By name: background, foreground, cursor, selection, ansi (colors 0 to 15), and
# window: background, text, muted, border and accent for everything else.
COLOR_SCHEMES: dict[str, dict[str, Any]] = json.loads(
    Path(__file__).with_name("color_schemes.json").read_text(encoding="utf-8")
)


@dataclass(frozen=True)
class Appearance:
    font_family: str = "Cascadia Mono"
    font_size: int = 12
    color_scheme: str = "Campbell"
    cursor_style: str = "block"
    cursor_blink: bool = True

    @property
    def background(self) -> str:
        return COLOR_SCHEMES[self.color_scheme]["background"]

    def to_settings(self) -> dict[str, Any]:
        return {
            FONT_FAMILY: self.font_family,
            FONT_SIZE: self.font_size,
            COLOR_SCHEME: self.color_scheme,
            CURSOR_STYLE: self.cursor_style,
            CURSOR_BLINK: self.cursor_blink,
        }

    def to_json(self) -> str:
        """What terminal.js needs."""
        families = dict.fromkeys((self.font_family, *_FALLBACK_FONTS))
        return json.dumps({
            "fontFamily": ", ".join([*map(json.dumps, families), "monospace"]),
            "fontSize": self.font_size * 96 / 72,  # CSS pixels.
            "cursorStyle": self.cursor_style,
            "cursorBlink": self.cursor_blink,
            "colors": COLOR_SCHEMES[self.color_scheme],
        })  # fmt: skip


def load_appearance() -> Appearance:
    default = Appearance()
    size = settings.get(FONT_SIZE, default.font_size)
    scheme = settings.get(COLOR_SCHEME, default.color_scheme)
    cursor = settings.get(CURSOR_STYLE, default.cursor_style)
    return Appearance(
        font_family=settings.get(FONT_FAMILY, "") or default.font_family,
        font_size=min(max(size, MIN_FONT_SIZE), MAX_FONT_SIZE),
        color_scheme=scheme if scheme in COLOR_SCHEMES else default.color_scheme,
        cursor_style=cursor if cursor in CURSOR_STYLES else default.cursor_style,
        cursor_blink=settings.get(CURSOR_BLINK, default.cursor_blink),
    )


def is_dark(scheme: str) -> bool:
    return QColor(COLOR_SCHEMES[scheme]["background"]).lightnessF() < 0.5


def monospaced_families() -> list[str]:
    """Fixed-width fonts, without bitmap fonts, which the web view cannot show."""
    names = [
        name
        for name in QFontDatabase.families()
        if QFontDatabase.isFixedPitch(name)
        and QFontDatabase.isSmoothlyScalable(name)
        and not QFontDatabase.isPrivateFamily(name)
    ]
    # Japanese fonts are listed under their English and their Japanese name.
    found: dict[Any, str] = {}
    for name in sorted(names, key=lambda name: (not name.isascii(), name.lower())):
        font = QRawFont.fromFont(QFont(name))
        found.setdefault((font.fontTable("name").data(), font.weight()), name)
    return sorted(found.values(), key=str.lower)
