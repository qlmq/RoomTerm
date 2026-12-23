"""Keeps the windows of the tests off the screen."""

import ctypes
import os
from ctypes import wintypes

_GENERIC_ALL = 0x10000000

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.CreateDesktopW.restype = wintypes.HANDLE
_user32.CreateDesktopW.argtypes = (
    wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
)  # fmt: skip
_user32.SetThreadDesktop.argtypes = (wintypes.HANDLE,)


def hide_windows() -> None:
    """Move this thread to a new desktop of Windows, which is never shown. The focus there
    is its own: it is not taken from the user, nor from tests running at the same time.

    To be called before the first window. The desktop goes away with the process."""
    name = f"RoomTerm tests {os.getpid()}"
    desktop = _user32.CreateDesktopW(name, None, None, 0, _GENERIC_ALL, None)
    if not desktop or not _user32.SetThreadDesktop(desktop):
        raise ctypes.WinError(ctypes.get_last_error())
