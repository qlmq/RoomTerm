"""The virtual desktops of Windows: which one a window is on, and showing it on another.

This is all that Windows documents about them. It is told by the taskbar, so where there is
none, as on the desktop of the tests, nothing is known: a desktop is "" then. Detached
windows go with their main window, even if another desktop is told for them.
"""

from __future__ import annotations

import ctypes
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes

# After showing a window. It usually takes less than 0.1 s.
_KNOWN_TIMEOUT_S = 0.5

_CLSCTX_INPROC_SERVER = 1
_ELEMENT_NOT_FOUND = -0x7FFD7FD5  # TYPE_E_ELEMENTNOTFOUND: no such window or desktop.
_DWMWA_CLOAK = 13
_WH_CBT, _HCBT_ACTIVATE = 5, 5
# Places in the table of functions, after the three that every interface has.
_IS_ON_CURRENT, _GET_DESKTOP, _MOVE = 3, 4, 5


class _Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    @staticmethod
    def of(text: str) -> _Guid:
        return _Guid.from_buffer_copy(uuid.UUID(text).bytes_le)


_MANAGER_CLASS = _Guid.of("aa509086-5ca9-4c25-8f95-589d3c07b48a")
_MANAGER_INTERFACE = _Guid.of("a5cd92ff-29be-454c-8d04-d82879fb3f1b")

_METHOD = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_void_p)
_RELEASE = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
_EACH_WINDOW = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_HOOK = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

_ole32 = ctypes.WinDLL("ole32")
_ole32.CoCreateInstance.argtypes = (
    ctypes.POINTER(_Guid), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Guid),
    ctypes.POINTER(ctypes.c_void_p),
)  # fmt: skip
_user32 = ctypes.WinDLL("user32")
_user32.EnumWindows.argtypes = (_EACH_WINDOW, wintypes.LPARAM)
_user32.IsWindowVisible.argtypes = (wintypes.HWND,)
_user32.SetWindowsHookExW.argtypes = (ctypes.c_int, _HOOK, wintypes.HINSTANCE, wintypes.DWORD)
_user32.SetWindowsHookExW.restype = ctypes.c_void_p
_user32.UnhookWindowsHookEx.argtypes = (ctypes.c_void_p,)
_user32.CallNextHookEx.argtypes = (ctypes.c_void_p, *_HOOK._argtypes_)
_user32.CallNextHookEx.restype = ctypes.c_ssize_t
_kernel32 = ctypes.WinDLL("kernel32")
_dwmapi = ctypes.WinDLL("dwmapi")
_dwmapi.DwmSetWindowAttribute.argtypes = (
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
)  # fmt: skip

_manager: ctypes.c_void_p | None = None


def _function(index: int, kind: type) -> Callable[..., int]:
    table = ctypes.cast(_manager, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return kind(table[index])


def _call(index: int, window: int, argument: ctypes.Structure | wintypes.BOOL) -> bool:
    """Whether it worked."""
    global _manager
    if _manager is None:
        manager = ctypes.c_void_p()
        _ole32.CoCreateInstance(
            _MANAGER_CLASS, None, _CLSCTX_INPROC_SERVER, _MANAGER_INTERFACE, ctypes.byref(manager)
        )
        if not manager:
            return False
        _manager = manager
    result = _function(index, _METHOD)(_manager, window, ctypes.byref(argument))
    if result < 0 and result != _ELEMENT_NOT_FOUND:
        # With a new one next time: the taskbar may have been started again.
        _function(2, _RELEASE)(_manager)
        _manager = None
    return result == 0


def desktop_of(window: int) -> str:
    found = _Guid()
    if not _call(_GET_DESKTOP, window, found) or not any(found.data):
        return ""
    return str(uuid.UUID(bytes_le=bytes(found.data)))


def is_in_view(window: int) -> bool:
    """Whether its desktop is the one showing now, also if that is not known."""
    found = wintypes.BOOL()
    return not _call(_IS_ON_CURRENT, window, found) or bool(found)


def current() -> str:
    """The desktop showing now, as told by any window on it."""
    found = ""

    def look(window: int, _) -> bool:
        nonlocal found
        if _user32.IsWindowVisible(window) and is_in_view(window):
            found = desktop_of(window)
        return not found

    _user32.EnumWindows(_EACH_WINDOW(look), 0)
    return found


@contextmanager
def showing_on(window: int, desktop: str) -> Iterator[None]:
    """For showing the window, not shown yet, on that desktop, or on the current one if it
    is gone or not known. On another, it is not activated, which would switch to that."""
    try:
        target = _Guid.of(desktop)
    except ValueError:
        target = None
    if target is None or desktop == current():
        yield
        return
    # Only a window that is shown can be moved, and it is shown on the current one first.
    _cloak(window, True)
    try:
        with _nothing_activated():
            yield
        deadline = time.monotonic() + _KNOWN_TIMEOUT_S
        while not desktop_of(window) and time.monotonic() < deadline:
            time.sleep(0.005)
        _call(_MOVE, window, target)
    finally:
        _cloak(window, False)


@contextmanager
def _nothing_activated() -> Iterator[None]:
    """Refuse it to all windows of this thread. Showing a window without activating it, as
    Qt can, would not maximize it."""

    @_HOOK
    def refuse(code: int, first: int, second: int) -> int:
        return code == _HCBT_ACTIVATE or _user32.CallNextHookEx(None, code, first, second)

    hook = _user32.SetWindowsHookExW(_WH_CBT, refuse, None, _kernel32.GetCurrentThreadId())
    try:
        yield
    finally:
        _user32.UnhookWindowsHookEx(hook)


def _cloak(window: int, is_cloaked: bool) -> None:
    """Hide the window from the user, and those detached from it, but not from Windows."""
    value = wintypes.BOOL(is_cloaked)
    _dwmapi.DwmSetWindowAttribute(window, _DWMWA_CLOAK, ctypes.byref(value), 4)
