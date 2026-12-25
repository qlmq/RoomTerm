"""What RoomTerm is asked to open when it is started: `roomterm [--tab | ...] [FOLDER]`."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
from dataclasses import asdict, dataclass

# Where a pane for a folder can open, and what the option for it does.
PLACES = {
    "window": "in a new window",
    "tab": "as a tab of the active window",
    "float": "in a detached window of the active window",
    "right": "in the active window, split to the right",
    "down": "in the active window, split down",
}
DEFAULT_PLACE = "window"

_MB_ICONERROR = 0x10


@dataclass(frozen=True)
class OpenRequest:
    folder: str
    place: str | None = None  # None for that from the settings.

    def to_bytes(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    @staticmethod
    def from_bytes(data: bytes) -> OpenRequest | None:
        """None for a start without arguments, or if it is not understood."""
        try:
            request = OpenRequest(**json.loads(data))
        except (ValueError, TypeError):
            return None
        if not isinstance(request.folder, str):
            return None
        return request if request.place in (None, *PLACES) else OpenRequest(request.folder)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        if sys.stderr is None:  # Without a console, as from a shortcut.
            ctypes.windll.user32.MessageBoxW(None, message, "RoomTerm", _MB_ICONERROR)
        super().error(message)


def parse(arguments: list[str]) -> OpenRequest | None:
    """None without arguments. Exits with a message if they are wrong."""
    parser = _Parser(prog="roomterm", description="Open a pane in a folder.", allow_abbrev=False)
    parser.add_argument(
        "folder", nargs="?", default=".", metavar="FOLDER",
        help="where the shell starts; the current folder if omitted",
    )  # fmt: skip
    places = parser.add_mutually_exclusive_group()
    for place, text in PLACES.items():
        places.add_argument(
            f"--{place}", dest="place", action="store_const", const=place, help=text
        )
    if not arguments:
        return None
    given = parser.parse_args(arguments)
    folder = existing_folder(given.folder)
    if folder is None:
        parser.error(f"not found: {given.folder}")
    return OpenRequest(folder, given.place)


def existing_folder(path: str) -> str | None:
    """The folder, or for a file the one it is in."""
    full = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(full):
        return None
    return full if os.path.isdir(full) else os.path.dirname(full)
