"""Characters drawn by hand, to fill their cells without gaps in every font: lines and
corners of boxes, blocks, and the separators of Powerline prompts."""

from __future__ import annotations

import unicodedata

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF

# Left, top, width and height in eighths of the cell.
_BLOCKS = {
    0x2580: (0, 0, 8, 4), 0x2588: (0, 0, 8, 8), 0x2590: (4, 0, 4, 8),
    0x2594: (0, 0, 8, 1), 0x2595: (7, 0, 1, 8),
    **{0x2581 + n: (0, 7 - n, 8, 1 + n) for n in range(7)},
    **{0x2589 + n: (0, 0, 7 - n, 8) for n in range(7)},
}  # fmt: skip
# Bits: top left, top right, bottom left, bottom right.
_QUADRANTS = dict(zip(range(0x2596, 0x25A0), (4, 8, 1, 13, 9, 7, 11, 2, 6, 14)))
_SHADES = {0x2591: 0.25, 0x2592: 0.5, 0x2593: 0.75}
_ARCS = {0x256D: (1, 1), 0x256E: (-1, 1), 0x256F: (-1, -1), 0x2570: (1, -1)}
_POWERLINE = range(0xE0B0, 0xE0B4)

_LIGHT, _HEAVY, _DOUBLE = 1, 2, 3
_WEIGHTS = {"LIGHT": _LIGHT, "SINGLE": _LIGHT, "HEAVY": _HEAVY, "DOUBLE": _DOUBLE}
_SIDES = {
    "LEFT": ("left",), "RIGHT": ("right",), "UP": ("up",), "DOWN": ("down",),
    "HORIZONTAL": ("left", "right"), "VERTICAL": ("up", "down"),
}  # fmt: skip


def _box_lines(code: int) -> dict[str, int] | None:
    """The weight of the line to each side, read from the name of the character, such
    as BOX DRAWINGS DOWN LIGHT AND RIGHT HEAVY."""
    words = unicodedata.name(chr(code)).removeprefix("BOX DRAWINGS ").split()
    if "DASH" in words or "DIAGONAL" in words or "ARC" in words:
        return None
    lines: dict[str, int] = {}
    weight = None
    for part in " ".join(words).split(" AND "):
        own = [_WEIGHTS[word] for word in part.split() if word in _WEIGHTS]
        weight = own[0] if own else weight
        for word in part.split():
            for side in _SIDES.get(word, ()):
                lines[side] = weight or _LIGHT
    return lines


_BOXES = {code: found for code in range(0x2500, 0x2580) if (found := _box_lines(code))}

DRAWN = frozenset((*_BLOCKS, *_QUADRANTS, *_SHADES, *_ARCS, *_POWERLINE, *_BOXES))


def draw(
    painter: QPainter, code: int, x: int, y: int, width: int, height: int, color: QColor
) -> None:
    """Draw one of `DRAWN` into the cell at `x`, `y`."""
    if block := _BLOCKS.get(code):
        left, top, wide, high = block
        x0, x1 = round(left * width / 8), round((left + wide) * width / 8)
        y0, y1 = round(top * height / 8), round((top + high) * height / 8)
        painter.fillRect(x + x0, y + y0, max(1, x1 - x0), max(1, y1 - y0), color)
    elif quadrants := _QUADRANTS.get(code):
        half_width, half_height = round(width / 2), round(height / 2)
        for bit in range(4):
            if quadrants >> bit & 1:
                is_right, is_bottom = bit & 1, bit >> 1
                painter.fillRect(
                    x + half_width * is_right, y + half_height * is_bottom,
                    width - half_width if is_right else half_width,
                    height - half_height if is_bottom else half_height, color,
                )  # fmt: skip
    elif shade := _SHADES.get(code):
        shaded = QColor(color)
        shaded.setAlphaF(shade)
        painter.fillRect(x, y, width, height, shaded)
    elif lines := _BOXES.get(code):
        _draw_box(painter, lines, x, y, width, height, color)
    else:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if arc := _ARCS.get(code):
            _draw_arc(painter, *arc, x, y, width, height, color)
        else:
            _draw_powerline(painter, code, x, y, width, height, color)
        painter.restore()


def _thickness(width: int) -> int:
    return max(1, round(width / 8))


def _draw_box(painter, lines, x, y, width, height, color) -> None:
    light = _thickness(width)
    # Where the lines of each weight are, from the middle one: their start and thickness.
    parts = {
        _LIGHT: ((0, light),),
        _HEAVY: ((-light, 3 * light),),
        _DOUBLE: ((-light, light), (light, light)),
    }
    mid_x, mid_y = (width - light) // 2, (height - light) // 2
    for side, weight in lines.items():
        is_horizontal = side in ("left", "right")
        across = tuple(
            lines.get(each, 0)
            for each in (("up", "down") if is_horizontal else ("left", "right"))
        )
        opposite = {"left": "right", "right": "left", "up": "down", "down": "up"}[side]
        for offset, thickness in parts[weight]:
            start = light * _join(weight, offset, across, opposite in lines)
            if is_horizontal:
                left, right = mid_x + start, width
                if side == "left":
                    left, right = 0, mid_x + light - start
                top, high = mid_y + offset, thickness
                painter.fillRect(x + left, y + top, right - left, high, color)
            else:
                top, bottom = mid_y + start, height
                if side == "up":
                    top, bottom = 0, mid_y + light - start
                left, wide = mid_x + offset, thickness
                painter.fillRect(x + left, y + top, wide, bottom - top, color)


def _join(weight: int, offset: int, across: tuple[int, ...], goes_on: bool) -> int:
    """Where a line starts to meet those across it: 0 is the middle, and 1 is nearer to
    its end. `goes_on` is whether there is a line to the other side as well."""
    if _DOUBLE in across:
        if weight == _DOUBLE:  # At the inner corner, or around the outer one.
            return 1 if across[offset > 0] == _DOUBLE else -1
        if goes_on:
            return 0
        return 1 if across == (_DOUBLE, _DOUBLE) else -1
    return -1 if _HEAVY in across else 0


def _draw_arc(painter, to_x, to_y, x, y, width, height, color) -> None:
    light = _thickness(width)
    mid_x = x + (width - light) // 2 + light / 2
    mid_y = y + (height - light) // 2 + light / 2
    end_x = x + width if to_x > 0 else x
    end_y = y + height if to_y > 0 else y
    radius = min(abs(end_x - mid_x), abs(end_y - mid_y))
    path = QPainterPath(QPointF(end_x, mid_y))
    path.lineTo(mid_x + to_x * radius, mid_y)
    path.quadTo(mid_x, mid_y, mid_x, mid_y + to_y * radius)
    path.lineTo(mid_x, end_y)
    painter.setPen(QPen(color, light, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)


def _draw_powerline(painter, code, x, y, width, height, color) -> None:
    points_right = code in (0xE0B0, 0xE0B1)
    base, tip = (x, x + width) if points_right else (x + width, x)
    corners = [QPointF(base, y), QPointF(tip, y + height / 2), QPointF(base, y + height)]
    if code in (0xE0B0, 0xE0B2):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF(corners))
    else:
        painter.setPen(QPen(color, _thickness(width)))
        painter.drawPolyline(QPolygonF(corners))
