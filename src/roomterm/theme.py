"""Colors, icons and style sheets for everything outside the terminal itself.

The colors in use are those from the settings. Windows with a color scheme of their own ask
for everything in its colors instead."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import PySide6QtAds as ads
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

from roomterm.appearance import COLOR_SCHEMES, Appearance, TabStyle, is_dark
from roomterm.profiles import ShellProfile

_ICONS = Path(__file__).with_name("icons")

# Of everything but the terminals, after the font chosen in the settings.
_FONTS = ["Segoe UI Variable Text", "Segoe UI", "Yu Gothic UI"]


@dataclass(frozen=True)
class Colors:
    """The window's colors: the "window" part of a color scheme, and shades of it."""

    chrome: str  # Title bar and tab bars.
    text: str
    muted: str
    border: str
    accent: str
    terminal: str  # The active tab blends into the terminal below it.

    @classmethod
    def of(cls, scheme: str) -> Colors:
        colors = COLOR_SCHEMES[scheme]
        window = dict(colors["window"])
        return cls(
            chrome=window.pop("background"), terminal=colors["background"], **window
        )

    @property
    def dialog(self) -> str:
        return _mix(self.chrome, self.text, 0.03)

    @property
    def popup(self) -> str:
        return _mix(self.chrome, self.text, 0.06)

    @property
    def icon(self) -> str:
        return _mix(self.chrome, self.text, 0.85)

    @property
    def hover(self) -> str:
        return _translucent(self.text, 0.09)

    @property
    def pressed(self) -> str:
        return _translucent(self.text, 0.05)

    @property
    def on_accent(self) -> str:
        return "#000000" if QColor(self.accent).lightnessF() > 0.45 else "#ffffff"


def _mix(color: str, other: str, share: float) -> str:
    one, two = QColor(color), QColor(other)
    return QColor.fromRgbF(*(
        a + (b - a) * share for a, b in zip(one.getRgbF()[:3], two.getRgbF()[:3])
    )).name()  # fmt: skip


def _translucent(color: str, alpha: float) -> str:
    red, green, blue, _ = QColor(color).getRgb()
    return f"rgba({red}, {green}, {blue}, {round(alpha * 255)})"


_colors = Colors.of(Appearance().color_scheme)
_fonts = _FONTS


def colors() -> Colors:
    """The colors in use, except in windows with their own."""
    return _colors


SCHEME_ICON_SIZE = QSize(72, 18)
_SCALES = (1, 1.25, 1.5, 1.75, 2, 2.5, 3)
# By object name: the docking library's icon, and ours.
_DOCK_ICONS = {
    "tabCloseButton": (ads.TabCloseIcon, "tab-close"),
    "tabsMenuButton": (ads.DockAreaMenuIcon, "tabs-menu"),
}


def _window_style(c: Colors) -> str:
    return f"""
QMainWindow {{ background: {c.chrome}; }}
#tabList {{ background: {c.chrome}; border: none; outline: 0; }}
QToolTip {{
    background: {c.popup}; color: {c.text}; border: 1px solid {c.border}; padding: 4px 6px;
}}
#titleBar {{ background: {c.chrome}; }}
#titleBar QToolButton {{ background: transparent; border: none; }}
#titleBar QToolButton[role="tool"] {{ border-radius: 6px; }}
#titleBar #logo::menu-indicator, #titleBar #more::menu-indicator {{ image: none; }}
#titleBar QToolButton:hover, #titleBar QToolButton[hovered="true"] {{ background: {c.hover}; }}
#titleBar QToolButton:checked {{ background: {c.pressed}; }}
#titleBar QToolButton:pressed {{ background: {c.pressed}; }}
#titleBar #separator {{ background: {c.border}; margin: 0 6px; }}
#titleBar #closeButton:hover {{ background: #c42b1c; }}
#titleBar #closeButton:pressed {{ background: #a3261a; }}
"""


def dock_style(tabs: TabStyle, c: Colors) -> str:
    """For the docking area, in the font last applied."""
    fonts = ", ".join(_quoted(name) for name in _with_fallback(tabs.font_family, *_fonts))
    height = tabs.height - 2  # Without the border.
    # That away from the terminal, which can be another one in each group of tabs.
    edges = "".join(f"""
ads--CDockWidgetTab[edge="{edge}"] {{
    border-{edge}: 2px solid transparent;
    border-{edge}-left-radius: 6px; border-{edge}-right-radius: 6px;
}}
ads--CDockWidgetTab[edge="{edge}"][focused="true"] {{ border-{edge}-color: {c.accent}; }}
ads--CDockWidgetTab[edge="{edge}"][outlined="true"] {{
    border-{edge}-color: {c.accent};
    border-left: 1px solid {c.accent}; border-right: 1px solid {c.accent};
    padding: 0 3px 0 7px;  /* As wide as the others. */
}}
""" for edge in ("top", "bottom"))
    return f"""
ads--CDockContainerWidget, ads--CDockAreaWidget, ads--CDockAreaTitleBar,
ads--CDockAreaTabBar, #tabsContainerWidget {{ background: {c.chrome}; border: none; }}
ads--CDockContainerWidget > QSplitter {{ padding: 0; }}
ads--CDockSplitter::handle {{ background: {c.chrome}; }}
ads--CDockSplitter::handle:hover {{ background: {c.accent}; }}
ads--CDockSplitter::handle:horizontal {{ width: 4px; }}
ads--CDockSplitter::handle:vertical {{ height: 4px; }}
ads--CDockAreaTitleBar {{ padding: 0; }}
ads--CDockWidget {{ background: {c.terminal}; border: none; }}

ads--CDockWidgetTab {{
    background: transparent; border: none; min-height: {height}px; padding: 0 4px 0 8px;
}}
{edges}
ads--CDockWidgetTab:hover {{ background: {c.hover}; }}
ads--CDockWidgetTab[activeTab="true"] {{ background: {c.terminal}; }}
ads--CDockWidgetTab QLabel {{
    color: {c.muted}; font-family: {fonts}; font-size: {tabs.font_size}pt;
}}
ads--CDockWidgetTab[activeTab="true"] QLabel {{ color: {c.text}; }}

#tabCloseButton {{
    background: transparent; border: none; border-radius: 4px;
    padding: 2px; margin: 0 2px;
}}
#tabCloseButton:hover {{ background: {c.hover}; }}
#tabCloseButton:pressed {{ background: {c.pressed}; }}
/* The heading of the tab list, smaller than what it lists. */
#listHeading[activeTab="true"] {{ background: transparent; min-height: {max(18, height - 8)}px; }}
#listHeading[activeTab="true"] QLabel {{
    color: {c.muted}; font-size: {max(8, tabs.font_size - 2)}pt; font-weight: 600;
}}
ads--CTitleBarButton {{ background: transparent; border: none; border-radius: 4px; padding: 4px; }}
ads--CTitleBarButton:hover {{ background: {c.hover}; }}
#tabsMenuButton::menu-indicator {{ image: none; }}
ads--CDockOverlayCross {{
    qproperty-iconFrameColor: {c.accent}; qproperty-iconBackgroundColor: {c.chrome};
    qproperty-iconOverlayColor: {_translucent(c.accent, 0.31)}; qproperty-iconArrowColor: {c.text};
}}
""" + scroll_bar_style(c)  # That of the tab list.


def tab_font(tabs: TabStyle) -> QFont:
    """That of the tabs, as in `dock_style`."""
    font = QFont(QApplication.font())
    font.setFamilies(_with_fallback(tabs.font_family, *_fonts))
    font.setPointSizeF(tabs.font_size)
    return font


def _with_fallback(*names: str) -> list[str]:
    return list(dict.fromkeys(name for name in (*names, *_FONTS) if name))


def _quoted(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _menu_style(c: Colors) -> str:
    return f"""
QMenu {{
    background: {c.popup}; color: {c.text}; border: 1px solid {c.border}; padding: 4px;
}}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 4px; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::icon:checked {{ background: {c.hover}; border-radius: 4px; }}
QMenu::item:selected {{ background: {c.hover}; }}
QMenu::item:disabled {{ color: {c.muted}; }}
QMenu::separator {{ height: 1px; background: {c.border}; margin: 4px 8px; }}
"""


def schemes_style(c: Colors) -> str:
    """For the list of the color schemes."""
    return f"""
#schemes {{ background: {c.chrome}; border: 1px solid {c.border}; border-radius: 6px; outline: 0; }}
#schemes::item {{ padding: 0 6px; color: {c.text}; }}
#schemes::item:hover {{ background: {c.pressed}; }}
#schemes::item:selected {{ background: {c.hover}; color: {c.text}; }}
#schemes::item:disabled {{ background: transparent; color: {c.muted}; }}
"""


def scroll_bar_style(c: Colors) -> str:
    """Windows would draw it light or dark by the colors of the app, not by these."""
    return f"""
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {_translucent(c.text, 0.3)}; border-radius: 3px; min-height: 24px; margin: 2px;
}}
QScrollBar::handle:vertical:hover {{ background: {_translucent(c.text, 0.5)}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
"""


def own_style(c: Colors) -> str:
    """For a window with its own colors."""
    return _window_style(c) + _menu_style(c)


def _dialog_style(c: Colors, font_size: int) -> str:
    return f"""
QDialog {{ background: {c.dialog}; }}
#sidebar {{
    background: {c.chrome}; border: none; padding: 10px 8px; outline: 0;
}}
#sidebar::item {{ padding: 0 10px; margin: 1px 0; border-radius: 6px; color: {c.text}; }}
#sidebar::item:hover {{ background: {c.pressed}; }}
#sidebar::item:selected {{ background: {c.hover}; color: {c.text}; }}
#buttons {{ background: {c.chrome}; border: 1px solid {c.border}; border-radius: 6px; outline: 0; }}
#buttons::item {{ padding: 0 6px; color: {c.text}; }}
#buttons::item:hover {{ background: {c.pressed}; }}
#buttons::item:selected {{ background: {c.hover}; color: {c.text}; }}
#sessions {{
    background: {c.chrome}; border: 1px solid {c.border}; border-radius: 6px; outline: 0;
    show-decoration-selected: 0;
}}
#sessions::item {{ color: {c.text}; padding: 0 6px; }}
#sessions::item:hover {{ background: {c.pressed}; }}
#sessions::item:selected {{ background: {c.hover}; color: {c.text}; }}
#heading {{ font-size: {round(font_size * 5 / 3)}pt; font-weight: 600; }}
#group {{ font-weight: 600; }}
#note {{ color: {c.muted}; }}
"""


# Icons drawn as a letter on a colored tile, by profile icon name.
_TILE_COLORS = {"wsl": "#c26a10", "git": "#c8402a"}
_OWN_TILE_COLOR = "#23786f"

TURNING_STEPS = 10  # Of a full turn of the icons below.


def working_icon(step: int) -> QIcon:
    """The mark of Claude Code, turning: a ray in front, and the others fading behind it."""
    rays = "".join(
        f'<path d="M8 4.6V1.4" transform="rotate({(step - behind) % TURNING_STEPS * 36} 8 8)" '
        f'opacity="{max(1 - behind * 0.12, 0.15):.2f}"/>'
        for behind in range(TURNING_STEPS)
    )
    return QIcon(_render(
        '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16" '
        f'stroke="#d97757" stroke-width="1.8" stroke-linecap="round">{rays}</svg>'
    ))  # fmt: skip


def background_icon(step: int) -> QIcon:
    """The mark of Claude Code, with a ring that turns: a command goes on."""
    svg = (_ICONS / "claude-shell.svg").read_text(encoding="utf-8")
    return QIcon(_render(svg.replace("rotate(0 ", f"rotate({step * 360 // TURNING_STEPS} ")))


def shell_icon(profile: ShellProfile) -> QIcon:
    if (_ICONS / f"shell-{profile.icon}.svg").is_file():
        return icon(f"shell-{profile.icon}")
    letter = "$" if profile.icon == "git" else profile.name[:1].upper()

    def paint(painter: QPainter) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_TILE_COLORS.get(profile.icon, _OWN_TILE_COLOR)))
        painter.drawRoundedRect(QRectF(0.5, 1, 15, 14), 3.5, 3.5)
        font = QFont("Segoe UI")
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(QRectF(0, 0.5, 16, 15), Qt.AlignmentFlag.AlignCenter, letter)

    result = QIcon()
    for scale in (1, 1.5, 2, 3):
        result.addPixmap(_painted(QSize(16, 16), paint, scale))
    return result


def scheme_icon(scheme: dict[str, Any]) -> QIcon:
    """A strip of the scheme's background with its text and main ANSI colors."""
    width, height = SCHEME_ICON_SIZE.toTuple()

    def paint(painter: QPainter) -> None:
        painter.setPen(QColor(128, 128, 128, 110))
        painter.setBrush(QColor(scheme["background"]))
        painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), 4, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        for index, color in enumerate([scheme["foreground"], *scheme["ansi"][1:7]]):
            painter.setBrush(QColor(color))
            painter.drawEllipse(QRectF(6 + index * 9, height / 2 - 3, 6, 6))

    pixmap = _painted(SCHEME_ICON_SIZE, paint, 2)  # Sharp on scaled displays too.
    pixmap.setDevicePixelRatio(2)
    result = QIcon()
    # Without the second one, Qt would tint the icon of the selected row.
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
        result.addPixmap(pixmap, mode)
    return result


def icon(name: str, c: Colors | None = None) -> QIcon:
    """An icon from icons/, with its placeholder colors replaced by these, or by those in
    use. Those of the shells stay as they are."""
    svg = (_ICONS / f"{name}.svg").read_text(encoding="utf-8")
    if not name.startswith("shell-"):
        svg = _recolored(svg, c or _colors)
    return QIcon(_render(svg))  # A copy: the docking library deletes those it is given.


def app_icon() -> QIcon:
    """For the taskbar and the like: in its own colors, and also large."""
    return _render((_ICONS / "app.svg").read_text(encoding="utf-8"), 256)


def _recolored(svg: str, c: Colors) -> str:
    shown = {
        "#d0d0d0": c.icon, "#4cc2ff": c.accent, "#f0f0f0": c.text, "#7d8790": c.muted,
    }  # fmt: skip
    return re.sub("|".join(shown), lambda found: shown[found[0]], svg)


@lru_cache(maxsize=256)
def _render(svg: str, *more_sizes: int) -> QIcon:
    renderer = QSvgRenderer(svg.encode())
    result = QIcon()
    # The sizes used, at the usual display scales, so that Qt need not resize them.
    for size in sorted({round(n * s) for n in (10, 16, 18) for s in _SCALES} | {*more_sizes}):
        result.addPixmap(_painted(QSize(size, size), renderer.render))
    return result


def _painted(size: QSize, paint: Callable[[QPainter], None], scale: float = 1) -> QPixmap:
    """What `paint` draws on nothing within that size, enlarged by the scale."""
    pixmap = QPixmap(size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    paint(painter)
    painter.end()
    # A copy, since the pixmap keeps what painted it, which takes far more memory.
    return pixmap.copy()


def apply(app: QApplication, appearance: Appearance = Appearance()) -> None:
    """Set colors and font. The docking area (`dock_style`) and icons already set need
    to be updated separately."""
    global _colors, _fonts
    _render.cache_clear()  # Of the icons in other colors.
    scheme = appearance.color_scheme
    _colors = c = Colors.of(scheme)
    _fonts = _with_fallback(appearance.ui_font_family)
    # Matching standard controls and native title bars, whatever the system setting.
    app.styleHints().setColorScheme(
        Qt.ColorScheme.Dark if is_dark(scheme) else Qt.ColorScheme.Light
    )
    palette = QPalette()
    role = QPalette.ColorRole
    for color, roles in (
        (c.dialog, (role.Window,)),
        (c.popup, (role.Base, role.Button, role.ToolTipBase)),
        (c.chrome, (role.AlternateBase,)),
        (c.text, (role.WindowText, role.Text, role.ButtonText, role.ToolTipText)),
        (c.muted, (role.PlaceholderText,)),
        (c.accent, (role.Accent, role.Highlight, role.Link)),
        (c.on_accent, (role.HighlightedText,)),
    ):
        for each in roles:
            palette.setColor(each, QColor(color))
    for each in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, each, QColor(c.muted))
    app.setPalette(palette)
    font = QFont(app.font())
    font.setFamilies(_fonts)
    font.setPointSizeF(appearance.ui_font_size)
    app.setFont(font)
    app.setStyleSheet(
        own_style(c) + schemes_style(c) + _dialog_style(c, appearance.ui_font_size)
    )
    # Once more: the first style sheet gives menus and lists the fonts of Windows. Setting
    # the font only here would not reach the widgets of an open dialog.
    app.setFont(font)
    app.setWindowIcon(app_icon())
    # Docking buttons made from now on; `refresh_dock_icons` updates the others.
    for kind, name in _DOCK_ICONS.values():
        ads.CDockManager.iconProvider().registerCustomIcon(kind, icon(name))


def refresh_dock_icons(docks: QWidget, c: Colors) -> None:
    for object_name, (_, name) in _DOCK_ICONS.items():
        for button in docks.findChildren(QAbstractButton, object_name):
            button.setIcon(icon(name, c))
