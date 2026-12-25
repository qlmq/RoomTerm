"""Sessions kept to be opened later: named ones, and the latest automatic ones.

Each is a file of its own in a folder. Named sessions stay until they are deleted.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from roomterm.json_files import read_json, set_aside, write_json
from roomterm.session_store import SavedWindow, window_from_json, window_to_json

FORMAT_VERSION = 1
MAX_AUTOMATIC = 10  # Of each kind.

NAMED = "named"
REGULAR = "regular"
WINDOW_CLOSED = "window"
EXIT = "exit"
KINDS = (NAMED, REGULAR, WINDOW_CLOSED, EXIT)


@dataclass(frozen=True)
class KeptSession:
    id: str
    kind: str
    name: str  # Empty for automatic ones.
    saved_at: datetime
    windows: list[SavedWindow]


class SessionLibrary:
    """Reading leaves out unusable files; changing something may raise OSError."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def sessions(self) -> list[KeptSession]:
        """All sessions, the one saved last first."""
        found = [self.get(path.stem) for path in self._folder.glob("*.json")]
        return sorted(filter(None, found), key=lambda s: s.saved_at, reverse=True)

    def get(self, session_id: str) -> KeptSession | None:
        path = self._path(session_id)
        try:
            data = read_json(path)
            if data["version"] != FORMAT_VERSION or data["kind"] not in KINDS:
                raise ValueError("unsupported")
            return KeptSession(
                id=session_id,
                kind=data["kind"],
                name=str(data["name"]),
                saved_at=datetime.fromisoformat(data["saved_at"]),
                windows=[window_from_json(window) for window in data["windows"]],
            )
        except OSError:
            return None
        except (ValueError, KeyError, TypeError):
            set_aside(path)
            return None

    def add(self, kind: str, windows: list[SavedWindow], name: str = "") -> KeptSession | None:
        """Keep the windows that have panes, if any. The oldest automatic ones go."""
        windows = [_unlinked(window) for window in windows if window.panes]
        if not windows:
            return None
        now = datetime.now()
        session_id = f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        session = KeptSession(session_id, kind, name, now, windows)
        self._write(session)
        if kind != NAMED:
            older = [s for s in self.sessions() if s.kind == kind and s.id != session.id]
            for index, other in enumerate(older, start=1):
                if index >= MAX_AUTOMATIC or other.windows == windows:
                    self.delete(other.id)
        return session

    def replace_windows(self, session_id: str, windows: list[SavedWindow]) -> KeptSession | None:
        """Keep these windows in the session, instead of those it has."""
        session = self.get(session_id)
        windows = [_unlinked(window) for window in windows if window.panes]
        if session is None or not windows:
            return None
        session = replace(session, windows=windows, saved_at=datetime.now())
        self._write(session)
        return session

    def update_window(self, session_id: str, slot: int, window: SavedWindow) -> None:
        """Replace one window of a session, unless it is gone or nothing changed."""
        session = self.get(session_id)
        window = _unlinked(window)
        if session is None or slot >= len(session.windows) or not window.panes:
            return
        if session.windows[slot] == window:
            return
        windows = [*session.windows[:slot], window, *session.windows[slot + 1 :]]
        self._write(replace(session, windows=windows, saved_at=datetime.now()))

    def rename(self, session_id: str, name: str) -> None:
        """Name a session. An automatic one becomes a named one."""
        if session := self.get(session_id):
            self._write(replace(session, kind=NAMED, name=name))

    def delete(self, session_id: str) -> None:
        self._path(session_id).unlink(missing_ok=True)

    def _path(self, session_id: str) -> Path:
        return self._folder / f"{session_id}.json"

    def _write(self, session: KeptSession) -> None:
        data = {
            "version": FORMAT_VERSION,
            "kind": session.kind,
            "name": session.name,
            "saved_at": session.saved_at.isoformat(),
            "windows": [window_to_json(window) for window in session.windows],
        }
        write_json(self._path(session.id), data)


def _unlinked(window: SavedWindow) -> SavedWindow:
    return replace(window, session=None, slot=0)
