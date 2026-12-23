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
        self._raw = _resized(QRawFont.fromFont(self._font), pixel_size)
        self._glyphs = dict(zip(_ASCII, self._raw.glyphIndexesForString(_ASCII)))
        self._shapes: dict[str, Shape] = {}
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

    def shape(self, text: str) -> Shape:
        """Any text, with other fonts for what this one lacks."""
        if shape := self._shapes.get(text):
            return shape
        # Fonts often lack accents and the like as characters of their own.
        layout = QTextLayout(unicodedata.normalize("NFC", text), self._font)
        exact = QTextOption()
        exact.setUseDesignMetrics(True)  # Widths that are not rounded either.
        layout.setTextOption(exact)
        layout.beginLayout()
        line = layout.createLine()
        layout.endLayout()
        scale = self.pixel_size / self._font.pixelSize()
        baseline = line.y() + line.ascent()
        runs = layout.glyphRuns()
        for run in runs:
            run.setPositions(
                [QPointF(at.x(), at.y() - baseline) * scale for at in run.positions()]
            )
            run.setRawFont(_resized(run.rawFont(), self.pixel_size))
        shape = self._shapes[text] = Shape(tuple(runs), line.naturalTextWidth() * scale)
        return shape


def _resized(font: QRawFont, pixel_size: float) -> QRawFont:
    font = QRawFont(font)
    font.setPixelSize(pixel_size)
    return font


def _round(value: float) -> int:
    return math.floor(value + 0.5)
