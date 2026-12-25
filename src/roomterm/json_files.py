"""Reading and writing the JSON files in data/ without losing any."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

# Programs that scan or copy files, like a virus scanner, have them to themselves for a moment.
_ATTEMPTS, _PAUSE_S = 10, 0.03


def read_json(path: Path) -> Any:
    """Raises OSError if the file cannot be read, and ValueError if it is not JSON."""
    # utf-8-sig: Windows PowerShell and older editors write a BOM.
    return json.loads(_patiently(lambda: path.read_text(encoding="utf-8-sig")))


def write_json(path: Path, data: dict) -> None:
    """Raises OSError on failure, which leaves the file as it was."""
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write aside and swap, so a crash cannot leave a half-written file.
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())  # A power failure might leave an empty file otherwise.
        _patiently(lambda: os.replace(temporary, path))
    except OSError:
        with suppress(OSError):
            temporary.unlink()
        raise


def set_aside(path: Path) -> None:
    """Keep an unusable file as `*.broken`, since the next save replaces it."""
    with suppress(OSError):
        os.replace(path, path.with_name(path.name + ".broken"))


def _patiently[T](act: Callable[[], T]) -> T:
    """Try again for a moment while another program has the file."""
    for _ in range(_ATTEMPTS - 1):
        try:
            return act()
        except PermissionError:
            time.sleep(_PAUSE_S)
    return act()
