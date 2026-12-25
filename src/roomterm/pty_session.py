"""One shell process attached to a pseudo console.

Reads and writes block, so each runs on its own thread; a third one watches for
the shell to exit or the pane to close. Output is coalesced and handed to the
GUI one batch at a time: the next batch is sent only after the terminal
acknowledges the previous one. When the terminal falls behind, the buffer fills,
the reader stops reading, and the console slows the program down.
"""

from __future__ import annotations

import codecs
import os
import queue
import shutil
import subprocess
import threading

from PySide6.QtCore import QObject, Qt, Signal, Slot

from roomterm import environment
from roomterm.conpty import ConPty
from roomterm.i18n import tr
from roomterm.profiles import ShellProfile

MAX_BUFFERED_CHARS = 1_000_000
MAX_BATCH_CHARS = 128 * 1024
SHELL_EXIT_GRACE_MS = 2000


class PtySession(QObject):
    output = Signal(str)
    exited = Signal(int)

    _data_ready = Signal()

    def __init__(
        self,
        profile: ShellProfile,
        parent: QObject | None = None,
        console: ConPty | None = None,
    ) -> None:
        """Takes over `console`, one started in advance for this session."""
        super().__init__(parent)
        self._profile = profile
        self._console = console
        self._pty: ConPty | None = None
        self._cond = threading.Condition()
        self._buffer: list[str] = []
        self._buffered = 0
        self._notified = False
        self._eof = False
        self._closed = False
        self._in_flight = False
        self._exit_reported = False
        self._exit_code = 0
        self._writes: queue.SimpleQueue[str | None] = queue.SimpleQueue()
        self._data_ready.connect(self._flush, Qt.ConnectionType.QueuedConnection)

    @property
    def pid(self) -> int | None:
        return self._pty.pid if self._pty else None

    def start(self, cols: int, rows: int) -> None:
        """Launch the shell, unless already closed. Raises OSError on failure."""
        if self._closed:
            return
        exe, *args = self._profile.command
        path = shutil.which(os.path.expandvars(exe))
        if path is None:
            raise FileNotFoundError(tr("{program} was not found").format(program=exe))
        pty, self._console = self._console, None
        if pty:
            pty.resize(cols, rows)
        else:
            pty = ConPty(cols, rows)
        pty.start(
            subprocess.list2cmdline([path, *args]),
            self._profile.working_directory,
            environment.for_programs(self._profile.env),
        )
        self._pty = pty
        reader = threading.Thread(target=self._read_loop, args=(pty,), daemon=True)
        writer = threading.Thread(target=self._write_loop, args=(pty,), daemon=True)
        # Not a daemon thread: the app must not exit before the shell is gone.
        watcher = threading.Thread(target=self._watch, args=(pty, reader, writer))
        for thread in (reader, writer, watcher):
            thread.start()

    def write(self, text: str) -> None:
        self._writes.put(text)

    def resize(self, cols: int, rows: int) -> None:
        if self._pty and cols > 0 and rows > 0:
            self._pty.resize(cols, rows)

    @Slot()
    def acknowledge(self) -> None:
        """The terminal has processed the last batch from `output`."""
        self._in_flight = False
        self._flush()

    def close(self) -> None:
        """End the shell and every console program running in it."""
        with self._cond:
            if self._closed:
                return
            self._closed = True
            if self._console:
                self._console.discard()
            # After the exit was reported the watcher may have freed the handles.
            if self._pty and not self._eof:
                self._pty.request_stop()
            self._cond.notify_all()

    def _watch(
        self, pty: ConPty, reader: threading.Thread, writer: threading.Thread
    ) -> None:
        pty.wait_for_exit_or_stop()
        # The reader is still running and drains what this flushes.
        pty.close_console()
        # A shell closed while still starting up misses the notification to exit.
        if not pty.wait_for_exit(SHELL_EXIT_GRACE_MS):
            pty.terminate()
        self._writes.put(None)
        reader.join()
        writer.join()
        pty.release()

    def _read_loop(self, pty: ConPty) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while data := pty.read():
            if text := decoder.decode(data):
                self._push(text)
        # Closing the console ends the output, which can precede the exit itself.
        pty.wait_for_exit(SHELL_EXIT_GRACE_MS)
        self._exit_code = pty.exit_code()
        with self._cond:
            self._eof = True
            if not self._closed:
                self._data_ready.emit()

    def _push(self, text: str) -> None:
        """Hand over output, waiting for room; discards it once closed."""
        with self._cond:
            self._cond.wait_for(
                lambda: self._closed or self._buffered < MAX_BUFFERED_CHARS
            )
            if self._closed:
                return
            self._buffer.append(text)
            self._buffered += len(text)
            if not self._notified:
                self._notified = True
                self._data_ready.emit()

    def _write_loop(self, pty: ConPty) -> None:
        while (text := self._writes.get()) is not None:
            if not pty.write(text.encode("utf-8", "replace")):
                return

    @Slot()
    def _flush(self) -> None:
        if self._in_flight or self._closed:
            return
        with self._cond:
            self._notified = False
            text = "".join(self._buffer)
            batch, rest = text[:MAX_BATCH_CHARS], text[MAX_BATCH_CHARS:]
            self._buffer = [rest] if rest else []
            self._buffered = len(rest)
            finished = self._eof and not batch
            self._cond.notify_all()
        if batch:
            self._in_flight = True
            self.output.emit(batch)
        elif finished and not self._exit_reported:
            self._exit_reported = True
            self.exited.emit(self._exit_code)
