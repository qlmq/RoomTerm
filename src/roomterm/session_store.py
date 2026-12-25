"""The saved session: every window's layout and which pane runs which profile."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path, PureWindowsPath

from roomterm.i18n import tr
from roomterm.json_files import set_aside, write_json

FORMAT_VERSION = 2  # 1 had a single window's keys at the top level.

_NAMES_SHOWN = 3


@dataclass(frozen=True)
class SavedPane:
    id: str
    title: str
    profile: str
    # Where to start the shell, and what to type into it to resume a program.
    cwd: str | None = None
    command: str | None = None
    # Of Claude Code, if the user wants them back: the text in its input box, and what it
    # suggested there.
    draft: str | None = None
    suggestion: str | None = None


@dataclass(frozen=True)
class SavedWindow:
    geometry: bytes
    dock_state: bytes
    panes: list[SavedPane] = field(default_factory=list)
    focused: str | None = None
    # The named session this window belongs to, and which of its windows it is.
    session: str | None = None
    slot: int = 0
    name: str = ""  # Empty unless the user chose one.
    color_scheme: str = ""  # Empty for that from the settings.
    has_list: bool | None = None  # Whether the tab list is shown. None for the settings.
    list_width: int = 0  # 0 for that of the window used last.
    list_height: int = 0  # The same for a list above or below the panes.
    desktop: str = ""  # As in `virtual_desktops`.


def save_session(path: Path, windows: list[SavedWindow]) -> None:
    data = {"version": FORMAT_VERSION, "windows": [window_to_json(w) for w in windows]}
    write_json(path, data)


def load_session(path: Path) -> list[SavedWindow]:
    """Return the saved windows; none if there is no session or it is unusable.

    An unusable file is kept as `*.broken`, since the next save replaces it.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):
        text = ""
    try:
        data = json.loads(text)
        if data["version"] == 1:
            return [window_from_json(data)]
        if data["version"] != FORMAT_VERSION:
            raise ValueError(f"unsupported version {data['version']}")
        return [window_from_json(window) for window in data["windows"]]
    except (ValueError, KeyError, TypeError):
        set_aside(path)
        return []


def window_to_json(window: SavedWindow) -> dict:
    return {
        "geometry": base64.b64encode(window.geometry).decode("ascii"),
        "dock_state": base64.b64encode(window.dock_state).decode("ascii"),
        "panes": [asdict(pane) for pane in window.panes],
        "focused": window.focused,
        "session": window.session,
        "slot": window.slot,
        "name": window.name,
        "color_scheme": window.color_scheme,
        "has_list": window.has_list,
        "list_width": window.list_width,
        "list_height": window.list_height,
        "desktop": window.desktop,
    }


def window_from_json(data: dict) -> SavedWindow:
    """Raises ValueError, KeyError or TypeError if the data is unusable."""
    panes = [SavedPane(**pane) for pane in data["panes"]]
    if len({pane.id for pane in panes}) != len(panes):
        raise ValueError("duplicate pane id")
    return SavedWindow(
        geometry=base64.b64decode(data["geometry"], validate=True),
        dock_state=base64.b64decode(data["dock_state"], validate=True),
        panes=panes,
        focused=data.get("focused"),
        session=data.get("session"),
        slot=int(data.get("slot", 0)),
        name=str(data.get("name", "")),
        color_scheme=str(data.get("color_scheme", "")),
        has_list=None if data.get("has_list") is None else bool(data["has_list"]),
        list_width=int(data.get("list_width", 0)),
        list_height=int(data.get("list_height", 0)),
        desktop=str(data.get("desktop", "")),
    )


def describe(windows: list[SavedWindow]) -> str:
    """A name for windows without one, made of the names of its windows or, for those
    without, of their panes."""
    names: dict[str, None] = {}
    for window in windows:
        found = [window.name] if window.name else map(_pane_name, window.panes)
        names |= dict.fromkeys(found)
    shown = ", ".join(list(names)[:_NAMES_SHOWN])
    return f"{shown}, ..." if len(names) > _NAMES_SHOWN else shown or tr("Empty window")


def _pane_name(pane: SavedPane) -> str:
    """The tab's name if the user chose it, or else the folder where that tells more."""
    if is_automatic(pane.title, pane.profile) and pane.cwd and pane.cwd != str(Path.home()):
        return PureWindowsPath(pane.cwd).name or pane.cwd
    return pane.title


def is_automatic(title: str, profile: str) -> bool:
    """Whether a tab with this shell got the title without the user choosing it."""
    return bool(re.fullmatch(re.escape(profile) + r"( \(\d+\))?", title))
