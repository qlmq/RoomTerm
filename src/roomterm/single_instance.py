"""Makes a second start open a window in the RoomTerm already running.

A mutex tells which process came first, even while it is still starting. Connecting to
that process's named pipe asks it for a window; nothing is sent.
"""

from __future__ import annotations

import ctypes
import hashlib
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

_START_TIMEOUT_S = 15
_ERROR_ALREADY_EXISTS = 183
_ASFW_ANY = 0xFFFFFFFF

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_user32 = ctypes.WinDLL("user32")
_user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)


class SingleInstance:
    def __init__(self, folder: Path) -> None:
        """One process at a time may use `folder`."""
        digest = hashlib.sha256(str(folder).lower().encode()).hexdigest()[:16]
        self._name = f"RoomTerm-{digest}"
        self._mutex: int | None = None
        self._server = None

    def claim(self) -> bool:
        """True if this process is the one to run. Otherwise the running one has been
        asked for a window, and this process should end."""
        # Only this process, started by the user just now, may bring a window to the
        # front; pass that on.
        _user32.AllowSetForegroundWindow(_ASFW_ANY)
        deadline = time.monotonic() + _START_TIMEOUT_S
        while True:
            mutex = _kernel32.CreateMutexW(None, False, f"Local\\{self._name}")
            if ctypes.get_last_error() != _ERROR_ALREADY_EXISTS:
                self._mutex = mutex
                return True
            _kernel32.CloseHandle(mutex)
            # The other process may still be starting, or just be ending.
            if self._ask_for_window() or time.monotonic() > deadline:
                return False
            time.sleep(0.05)

    def _ask_for_window(self) -> bool:
        try:
            with open(rf"\\.\pipe\{self._name}", "wb", buffering=0):
                return True
        except OSError:
            return False

    def listen(self, on_window_wanted: Callable[[], object]) -> None:
        from PySide6.QtNetwork import QLocalServer

        self._server = server = QLocalServer()
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

        def accept() -> None:
            while connection := server.nextPendingConnection():
                connection.deleteLater()
                on_window_wanted()

        server.newConnection.connect(accept)
        server.listen(self._name)

    def release(self) -> None:
        """Let the next start run by itself, though this process has not ended yet."""
        if self._server:
            self._server.close()
            self._server = None
        if self._mutex:
            _kernel32.CloseHandle(self._mutex)
            self._mutex = None
