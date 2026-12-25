"""The environment variables of the programs that RoomTerm starts."""

from __future__ import annotations

import nt


def for_programs(own: dict[str, str] | None = None) -> dict[str, str]:
    """Those that RoomTerm was started with, and `own`, which replace them.

    `os.environ` also has what PySide6 adds: its folder, first in the PATH, where other
    programs with Qt would find the wrong libraries. After each restart it would be there
    once more. And all names are in capitals there, while Git Bash tells `$ProgramData`
    from `$PROGRAMDATA`.
    """
    found = dict(nt.environ)
    names = {name.upper(): name for name in found}
    for name, value in (own or {}).items():
        found[names.get(name.upper(), name)] = value
    return found
