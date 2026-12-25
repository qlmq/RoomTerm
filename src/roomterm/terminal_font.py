"""The font of the terminal in exactly the chosen size. Qt rounds that of a QFont to
whole pixels: 11 pt, which are 14.67 pixels, would become 15 and make the text wider
than in other terminals."""

from __future__ import annotations

import math
import unicodedata
from typing import NamedTuple

from PySide6.QtCore import QPointF
from PySide6.QtGui import QFont, QGlyphRun, QRawFont, QTextLayout, QTextOption

_ASCII = "".join(map(chr, range(32, 127)))
# Windows has many symbols, such as that for a pause, in this font and as colored emoji.
_SYMBOL_FONT = "Segoe UI Symbol"
_MAX_SHAPES = 4096


class Shape(NamedTuple):
    """Text ready to be drawn, on a baseline that starts at 0, 0."""

    runs: tuple[QGlyphRun, ...]
    width: float


class Face:
    """One of the regular, bold and italic faces."""

    def __init__(
        self, families: list[str], pixel_size: float, is_bold: bool, is_italic: bool
    ) -> None:
        self.pixel_size = pixel_size
        self._font = QFont()
        self._font.setFamilies(families)
        self._font.setPixelSize(max(1, round(pixel_size)))
        self._font.setBold(is_bold)
        self._font.setItalic(is_italic)
        self._font.setStyleHint(QFont.StyleHint.Monospace)
        self._symbol_font = QFont(self._font)
        self._symbol_font.setFamilies([*families, _SYMBOL_FONT])
        self._raw = _resized(QRawFont.fromFont(self._font), pixel_size)
        self._glyphs = dict(zip(_ASCII, self._raw.glyphIndexesForString(_ASCII)))
        self._shapes: dict[tuple[str, int], Shape] = {}
        self._places: list[QPointF] = []  # Of the cells in a row.

    def cell(self) -> tuple[int, int, int]:
        """The width and height of a cell, and the baseline from its top. Calculated
        as Windows Terminal does."""
        # In the size it was designed in, where nothing is rounded.
        units = self._raw.unitsPerEm()
        design = _resized(self._raw, units)
        scale = self.pixel_size / units
        advance = design.advancesForGlyphIndexes([self._glyphs["0"]])[0].x() * scale
        ascent, leading = design.ascent() * scale, design.leading() * scale
        exact_height = ascent + design.descent() * scale + leading
        height = _round(exact_height)
        baseline = _round(ascent + (leading + height - exact_height) / 2)
        return max(1, _round(advance)), max(1, height), baseline

    def ascii(self, text: str, cell_width: int) -> QGlyphRun:
        """One character per cell, without ligatures. The width must not change."""
        run = QGlyphRun()
        run.setRawFont(self._raw)
        run.setGlyphIndexes([*map(self._glyphs.__getitem__, text)])
        for n in range(len(self._places), len(text)):
            self._places.append(QPointF(n * cell_width, 0))
        run.setPositions(self._places[: len(text)])
        return run

    def shape(self, text: str, cell_width: int = 0) -> Shape:
        """Any text, with other fonts for what this one lacks. With a `cell_width`, it is
        a single character for one cell: not an emoji, which takes two, and made smaller
        if it would not fit."""
        key = text, cell_width
        if shape := self._shapes.get(key):
            return shape
        if len(self._shapes) >= _MAX_SHAPES:
            self._shapes.clear()  # Every step of composing with an input method is a text.
        font = self._symbol_font if cell_width else self._font
        # Fonts often lack accents and the like as characters of their own.
        layout = QTextLayout(unicodedata.normalize("NFC", text), font)
        exact = QTextOption()
        exact.setUseDesignMetrics(True)  # Widths that are not rounded either.
        layout.setTextOption(exact)
        layout.beginLayout()
        line = layout.createLine()
        layout.endLayout()
        scale = self.pixel_size / self._font.pixelSize()
        baseline = line.y() + line.ascent()
        runs = layout.glyphRuns()
        width, left, rise = line.naturalTextWidth() * scale, 0.0, 0.0
        is_too_wide = cell_width and width > cell_width
        if is_too_wide:
            # Other fonts leave much room beside a symbol: only its ink has to fit.
            # One pixel less, since glyphs are drawn at whole pixels only.
            left, right = _ink(runs) or (0, line.naturalTextWidth())
            scale *= min(1, max(1, cell_width - 1) / ((right - left) * scale))
            width = (right - left) * scale
            # Around the middle of the letters, so that it does not sink to the baseline.
            fit = scale * self._font.pixelSize() / self.pixel_size
            rise = self._raw.capHeight() / 2 * (1 - fit)
        for run in runs:
            places = [(at - QPointF(left, baseline)) * scale for at in run.positions()]
            if is_too_wide:  # Qt would round down, and so draw it too far to the left.
                places = [QPointF(round(at.x()), at.y() - rise) for at in places]
            run.setPositions(places)
            run.setRawFont(_resized(run.rawFont(), self._font.pixelSize() * scale))
        shape = self._shapes[key] = Shape(tuple(runs), width)
        return shape


def _ink(runs: list[QGlyphRun]) -> tuple[float, float] | None:
    """Where what is drawn starts and ends, if that is known."""
    boxes = [
        run.rawFont().pathForGlyph(glyph).boundingRect().translated(at)
        for run in runs
        for glyph, at in zip(run.glyphIndexes(), run.positions())
    ]
    boxes = [box for box in boxes if box.width() > 0]
    if not boxes:
        return None
    return min(box.left() for box in boxes), max(box.right() for box in boxes)


def _resized(font: QRawFont, pixel_size: float) -> QRawFont:
    font = QRawFont(font)
    font.setPixelSize(pixel_size)
    return font


def _round(value: float) -> int:
    return math.floor(value + 0.5)
