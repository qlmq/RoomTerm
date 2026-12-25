"""Keeps Python references alive while Qt destroys the objects behind them."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QTimer

_kept: dict[int, tuple[Any, ...]] = {}


def keep_until_destroyed(target: QObject, *related: Any) -> None:
    """Call this before closing an object that Qt will delete later.

    If the last Python reference goes away in the middle of the C++ destructors (for example
    when a connected lambda is released), the process crashes.
    """
    key = id(target)
    _kept[key] = (target, *related)
    target.destroyed.connect(lambda: QTimer.singleShot(0, lambda: _kept.pop(key, None)))
