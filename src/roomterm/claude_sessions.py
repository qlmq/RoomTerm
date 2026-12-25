"""Finds the Claude Code sessions running in shells, to mark their panes and to resume them
after a restart.

Claude Code describes each running session in `sessions/<pid>.json` in its own folder.
That is not documented and may change: whatever cannot be read counts as no session.
"""

from __future__ import annotations

import ctypes
import json
import os
from collections.abc import Collection
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class ClaudeSession:
    cwd: str
    command: str  # Typed into a shell in `cwd`, it brings the session back.
    is_busy: bool
    is_working: bool = False  # Unlike `is_busy`, only while it works on an answer.


def shells_with_claude(shell_pids: Collection[int]) -> dict[int, str]:
    """The shells that a session is running in, with its status: "busy" while it works,
    "waiting" for an answer of the user, "shell" while only a command of it runs in the
    background, or others such as "idle". Made to be called often."""
    found: dict[int, str] = {}
    for shell, data in _read_sessions(shell_pids):
        found.setdefault(shell, str(data.get("status", "idle")))
    return found


def find_sessions(shell_pids: Collection[int]) -> dict[int, ClaudeSession]:
    """The session running in each of the shells, by the shell's process ID."""
    projects = _folder() / "projects"
    found: dict[int, ClaudeSession] = {}
    for shell, data in _read_sessions(shell_pids):
        if shell in found:
            continue
        try:
            session_id = str(UUID(data["sessionId"]))  # Nothing else may be typed.
            # Without a message yet there is no conversation to resume.
            has_messages = any(projects.glob(f"*/{session_id}.jsonl"))
            found[shell] = ClaudeSession(
                cwd=str(data["cwd"]),
                command=f"claude --resume {session_id}" if has_messages else "claude",
                is_busy=data.get("status", "idle") != "idle",
                is_working=data.get("status") == "busy",
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def _folder() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _read_sessions(shell_pids: Collection[int]) -> list[tuple[int, dict[str, Any]]]:
    """What is told of the sessions running in the shells, each with its shell. A session may
    have started others: the one closest to the shell counts, and so comes first."""
    paths = list((_folder() / "sessions").glob("*.json"))
    if not paths or not shell_pids:
        return []  # Listing the processes takes far longer than the rest.
    parents = _parent_pids()
    found: list[tuple[int, int, dict[str, Any]]] = []
    for path in paths:
        try:
            ancestors = _ancestors(int(path.stem), parents)
            shell = next((pid for pid in ancestors if pid in shell_pids), None)
            if shell is None:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["kind"] == "interactive":
                found.append((ancestors.index(shell), shell, data))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    found.sort(key=lambda each: each[0])
    return [(shell, data) for _, shell, data in found]


def _ancestors(pid: int, parents: dict[int, int]) -> list[int]:
    result: list[int] = []
    while (pid := parents.get(pid, 0)) and pid not in result:
        result.append(pid)
    return result


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


_TH32CS_SNAPPROCESS = 2
_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
_kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
for _name in ("Process32FirstW", "Process32NextW"):
    getattr(_kernel32, _name).argtypes = (
        wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W),
    )  # fmt: skip
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)


def _parent_pids() -> dict[int, int]:
    """The parent of every running process; empty if they cannot be listed."""
    parents: dict[int, int] = {}
    entry = _PROCESSENTRY32W(dwSize=ctypes.sizeof(_PROCESSENTRY32W))
    # On failure the handle is invalid and the first call below returns 0.
    snapshot = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    more = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        parents[entry.th32ProcessID] = entry.th32ParentProcessID
        more = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    _kernel32.CloseHandle(snapshot)
    return parents
