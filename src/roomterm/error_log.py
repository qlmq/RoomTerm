"""Keeps unexpected errors in data/errors.log. Started from a shortcut, RoomTerm has no
console that would show them.

The file stays open: a crash outside of Python can only be written to an open one.
"""

from __future__ import annotations

import faulthandler
import os
import reprlib
import sys
import threading
import time
from collections import Counter
from collections.abc import Hashable
from contextlib import suppress
from pathlib import Path

_MAX_BYTES = 1_000_000  # Looked at when starting.
_END = b"\n\n"  # Of each entry, but not of what `faulthandler` writes.

_file: int | None = None
_counts: Counter[Hashable] = Counter()


def start(path: Path) -> None:
    """Without the file, if it cannot be written, RoomTerm works all the same."""
    global _file
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with suppress(OSError):  # There is none, or another RoomTerm has it open.
            if path.stat().st_size > _MAX_BYTES:
                os.replace(path, path.with_name(f"{path.stem}.old{path.suffix}"))
        file = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_BINARY)
    except OSError:
        return
    _date_crash(file)
    _file = file
    faulthandler.enable(file)
    sys.excepthook = _on_exception
    threading.excepthook = _on_thread_exception
    sys.unraisablehook = _on_unraisable


def write(message: str) -> None:
    """For problems that RoomTerm can go on with, without telling the user."""
    if sys.stderr:
        print(message, file=sys.stderr)
    _add(message, message)


def _date_crash(file: int) -> None:
    """Add the time to a crash at the end of the file, which has none."""
    status = os.fstat(file)
    if status.st_size:
        os.lseek(file, max(0, status.st_size - len(_END)), os.SEEK_SET)
        if os.read(file, len(_END)) != _END:
            _append(file, f"(The above is from {_time(status.st_mtime)}.)")


def _add(text: str, kind: Hashable) -> None:
    """Of errors that come again and again, only the 1st, 10th, 100th, ... is written."""
    _counts[kind] += 1
    count = _counts[kind]
    if _file is not None and str(count).rstrip("0") == "1":
        times = f", {count} times by now" if count > 1 else ""
        _append(_file, f"{_time(time.time())}{times}\n{text.rstrip()}")


def _append(file: int, text: str) -> None:
    with suppress(OSError):
        os.write(file, text.encode("utf-8", "backslashreplace") + _END)


def _time(seconds: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seconds))


def _add_exception(where: str, kind: type, error: BaseException | None, trace) -> None:
    import traceback  # Takes a while, and is seldom needed.

    lines = [(frame.f_code, line) for frame, line in traceback.walk_tb(trace)]
    text = "".join(traceback.format_exception(kind, error, trace))
    _add(where + text, (kind, *lines))


def _on_exception(kind, error, trace) -> None:
    if not issubclass(kind, KeyboardInterrupt):
        _add_exception("", kind, error, trace)
    sys.__excepthook__(kind, error, trace)


def _on_thread_exception(args) -> None:
    if args.exc_type is not SystemExit:
        name = args.thread.name if args.thread else "unknown"
        _add_exception(f"In thread {name}:\n", args.exc_type, args.exc_value, args.exc_traceback)
    threading.__excepthook__(args)


def _on_unraisable(args) -> None:
    where = f"{args.err_msg or 'Exception ignored in'}: {reprlib.repr(args.object)}\n"
    _add_exception(where, args.exc_type, args.exc_value, args.exc_traceback)
    sys.__unraisablehook__(args)
