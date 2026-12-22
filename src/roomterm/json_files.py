"""Reading and writing the JSON files in data/ without losing any."""

from __future__ import annotations

import json
import os
from pathlib import Path


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write aside and swap, so a crash cannot leave a half-written file.
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def set_aside(path: Path) -> None:
    """Keep an unusable file as `*.broken`, since the next save replaces it."""
    try:
        os.replace(path, path.with_name(path.name + ".broken"))
    except OSError:
        pass
