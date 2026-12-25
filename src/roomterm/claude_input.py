"""Reads the input box of Claude Code off the screen, to bring back after a restart what
was typed there, or suggested.

Nothing documents how the box looks: a line, "❯" or ">" with the text, and another line.
Whatever looks different counts as no box.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from typing import NamedTuple

from roomterm.ghostty_vt import FAINT, Row

# The second where TERM is not set, as in cmd and PowerShell but not in Git Bash.
_PROMPTS = ("❯\N{NO-BREAK SPACE}", ">\N{NO-BREAK SPACE}")
INDENT = 2  # Of the text, by the prompt.
_RULE = "───"
_SPARE_COLUMNS = 4  # Those of a row that its text does not use, with the indent.
_PART = 300  # Characters.
_MORE = re.compile(r"[↑↓] \d+ more")  # In the lines, when there is more than fits.
# Stands for something that is not on the screen.
_ATTACHMENT = re.compile(r"\[(Pasted text|Image|\.\.\.Truncated text) #\d+")


class Input(NamedTuple):
    text: str  # Empty if there is none.
    is_suggestion: bool = False  # Shown by Claude Code, not typed.


def read_input(rows: Sequence[Row], cols: int) -> Input | None:
    """What is in the box; None if there is no box, or not all of its text is shown."""
    lines = [_text(row) for row in rows]
    rules = [y for y, line in enumerate(lines) if line.startswith(_RULE)]
    if len(rules) < 2:
        return None
    first, end = rules[-2] + 1, rules[-1]
    if first == end or not lines[first].startswith(_PROMPTS):
        return None
    if _MORE.search(lines[first - 1]) or _MORE.search(lines[end]):
        return None
    text = _join([line[INDENT:] for line in lines[first:end]], cols - _SPARE_COLUMNS)
    if _ATTACHMENT.search(text):
        return None
    runs = [run for run in rows[first].runs if run.end > INDENT and (run.text or run.others)]
    # Depending on its settings, Claude Code draws the cursor itself, over the first character.
    if len(runs) > 1 and runs[0].start == INDENT and runs[0].bg != runs[1].bg:
        del runs[0]
    return Input(text, bool(text) and all(run.flags & FAINT for run in runs))


def find_empty(rows: Sequence[Row | None]) -> int | None:
    """The row of the box if there is nothing in it."""
    for y in range(len(rows) - 1, 0, -1):
        row, above = rows[y], rows[y - 1]
        if row and above and _text(row) in _PROMPTS and _text(above).startswith(_RULE):
            return y
    return None


def in_parts(text: str) -> list[str]:
    """To paste one after the other: Claude Code would show a long paste only as "[Pasted
    text]", which could not be read again."""
    lines = text.splitlines(keepends=True)
    return [
        line[start : start + _PART] for line in lines for start in range(0, len(line), _PART)
    ]


def cells(text: str) -> int:
    return sum(
        0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
        for c in text
    )


def _text(row: Row) -> str:
    found: dict[int, str] = {}
    for run in row.runs:
        found |= {run.start + n: c for n, c in enumerate(run.text)}
        for column, text, width in run.others:
            found[column] = text
            if width == 2:
                found[column + 1] = ""
    return "".join(found.get(x, " ") for x in range(max(found, default=-1) + 1)).rstrip(" ")


def _join(lines: list[str], width: int) -> str:
    """Undo the wrapping of long lines, which is at spaces where possible."""
    text = lines[0]
    for before, line in zip(lines, lines[1:]):
        used, word = cells(before), re.match(r"\S*", line)[0]
        if not before or not word or used + 1 + cells(word) <= width:
            text += "\n"  # There was room, so the user began this line.
        elif cells(before.split(" ")[-1] + word) <= width or used + cells(word[0]) <= width:
            text += " "  # Otherwise it was within a word too long for a row.
        text += line
    return text
