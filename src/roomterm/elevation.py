"""Windows whose shells have administrator rights.

Windows gives these rights to a whole process. Showing such a shell in a window without
them would let any program use the shell through that window. So RoomTerm is started
once more, as administrator ("elevated"). What to open is on the command line: the
elevated process takes no requests from others, and saves no windows.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import json
import subprocess
import sys
import time
import zlib
from collections.abc import Sequence
from ctypes import wintypes
from dataclasses import dataclass, field, replace
from pathlib import Path

from roomterm.session_store import SavedWindow, window_from_json, window_to_json

_TAKE_OVER_TIMEOUT_S = 10
_MAX_LENGTH = 30_000  # Windows allows 32,767 characters for the whole command line.

_CURRENT_PROCESS_TOKEN = -4
_TOKEN_ELEVATION_TYPE = 18
_TOKEN_ELEVATION = 20
_ELEVATION_TYPE_FULL = 2
_SEE_MASK_NOASYNC = 0x100
_SEE_MASK_FLAG_NO_UI = 0x400
_SW_SHOWNORMAL = 1
_ERROR_CANCELLED = 1223
_ASFW_ANY = 0xFFFFFFFF


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIcon", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_shell32.ShellExecuteExW.argtypes = (ctypes.POINTER(_SHELLEXECUTEINFOW),)
_advapi32 = ctypes.WinDLL("advapi32")
_advapi32.GetTokenInformation.argtypes = (
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)  # fmt: skip
_user32 = ctypes.WinDLL("user32")
_user32.RegisterWindowMessageW.argtypes = (wintypes.LPCWSTR,)
_user32.PostMessageW.argtypes = (
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
)  # fmt: skip
_user32.IsWindow.argtypes = (wintypes.HWND,)
_user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)

# Asks a window to close, since the elevated process is about to open its panes.
TAKE_OVER_MESSAGE = _user32.RegisterWindowMessageW("RoomTermTakeOver")


@dataclass(frozen=True)
class Request:
    """What the elevated process opens: `windows`, or else a new one with `shell`."""

    shell: str = ""
    windows: list[SavedWindow] = field(default_factory=list)
    replaces: int = 0  # Handle of the window that has the panes until now.


def is_admin() -> bool:
    """Whether this process has administrator rights."""
    return bool(_token_information(_TOKEN_ELEVATION))


def is_elevated() -> bool:
    """Whether it has them unlike the user's other programs. Without User Account
    Control, all have them."""
    return _token_information(_TOKEN_ELEVATION_TYPE) == _ELEVATION_TYPE_FULL


def _token_information(kind: int) -> int:
    value, size = wintypes.DWORD(), wintypes.DWORD()
    _advapi32.GetTokenInformation(
        _CURRENT_PROCESS_TOKEN, kind, ctypes.byref(value), 4, ctypes.byref(size)
    )
    return value.value


def to_arguments(request: Request) -> list[str]:
    arguments = []
    if request.shell:
        arguments.append(f"--shell={request.shell}")
    if request.windows:
        packed = _packed(request.windows)
        if len(packed) > _MAX_LENGTH:  # What is in an input box can be of any length.
            packed = _packed([_without_input(window) for window in request.windows])
        arguments.append(f"--windows={packed}")
    if request.replaces:
        arguments.append(f"--replaces={request.replaces}")
    return arguments


def _packed(windows: list[SavedWindow]) -> str:
    data = json.dumps([window_to_json(window) for window in windows])
    return base64.b64encode(zlib.compress(data.encode(), 9)).decode("ascii")


def _without_input(window: SavedWindow) -> SavedWindow:
    panes = [replace(pane, draft=None, suggestion=None) for pane in window.panes]
    return replace(window, panes=panes)


def from_arguments(arguments: Sequence[str]) -> Request:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--shell", default="")
    parser.add_argument("--windows", default="")
    parser.add_argument("--replaces", type=int, default=0)
    found, _ = parser.parse_known_args(arguments)
    windows = []
    if found.windows:
        data = json.loads(zlib.decompress(base64.b64decode(found.windows)))
        windows = [window_from_json(window) for window in data]
    return Request(found.shell, windows, found.replaces)


def start(request: Request, parent: int) -> bool:
    """Start RoomTerm as administrator; `parent` is the window that asks for it.

    False if the user declined. Raises OSError if it cannot be started.
    """
    program = Path(sys.executable).with_name("pythonw.exe")  # Without a console window.
    info = _SHELLEXECUTEINFOW(
        cbSize=ctypes.sizeof(_SHELLEXECUTEINFOW),
        fMask=_SEE_MASK_NOASYNC | _SEE_MASK_FLAG_NO_UI,
        hwnd=parent,
        lpVerb="runas",
        lpFile=str(program),
        lpParameters=subprocess.list2cmdline(["-m", "roomterm", *to_arguments(request)]),
        # Python also imports from this folder: never from whichever is the current one.
        lpDirectory=str(Path(__file__).resolve().parents[1]),
        nShow=_SW_SHOWNORMAL,
    )
    allow_foreground()
    if _shell32.ShellExecuteExW(ctypes.byref(info)):
        return True
    error = ctypes.get_last_error()
    if error == _ERROR_CANCELLED:
        return False
    raise ctypes.WinError(error)


def allow_foreground() -> None:
    """Let the other process bring its window to the front, as this one could."""
    _user32.AllowSetForegroundWindow(_ASFW_ANY)


def take_over(window: int) -> bool:
    """Have the other process close its window, and with it the shells. False if it
    does not, as while it shows a dialog."""
    _user32.PostMessageW(window, TAKE_OVER_MESSAGE, 0, 0)
    deadline = time.monotonic() + _TAKE_OVER_TIMEOUT_S
    while _user32.IsWindow(window):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True
