"""Images pasted into a terminal that are no files, such as those copied in a browser. They
are saved, since a terminal can only be given their paths."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from PySide6.QtGui import QImage

from roomterm import elevation, paths

KEPT_DAYS = 7
_QUALITY = 80  # Of the compression only: large ones take a third less time than by default.


def save(image: QImage) -> Path | None:
    """The new file, or None if it cannot be written."""
    remove_old()
    path = paths.PASTED_IMAGES_DIR / f"{datetime.now():%Y%m%d-%H%M%S-%f}.png"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return path if image.save(str(path), "PNG", _QUALITY) else None


def remove_old() -> None:
    if elevation.is_admin():
        return  # Any program could make the folder a link to one of the administrator's.
    oldest = time.time() - KEPT_DAYS * 24 * 60 * 60
    for path in paths.PASTED_IMAGES_DIR.glob("*.png"):
        try:
            if path.stat().st_mtime < oldest:
                path.unlink()
        except OSError:
            pass  # Another program has it open: the next time.
