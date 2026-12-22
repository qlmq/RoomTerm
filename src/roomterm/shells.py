"""Finds the shells installed on this computer."""

from __future__ import annotations

import os
import shutil
import winreg
from pathlib import Path

from roomterm.profiles import ShellProfile

_LXSS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
_GIT_KEY = r"SOFTWARE\GitForWindows"


def installed_shells() -> list[ShellProfile]:
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    programs = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    git = _git_folder()
    candidates = [
        ("PowerShell", "powershell",
         system / "WindowsPowerShell" / "v1.0" / "powershell.exe", ["-NoLogo"]),
        ("PowerShell 7", "pwsh",
         shutil.which("pwsh.exe") or programs / "PowerShell" / "7" / "pwsh.exe", ["-NoLogo"]),
        ("Command Prompt", "cmd", system / "cmd.exe", []),
        *(
            (name, "wsl", system / "wsl.exe", ["-d", name, "--cd", "~"])
            for name in _wsl_distributions()
        ),
        ("Git Bash", "git", git / "bin" / "bash.exe" if git else None, ["--login", "-i"]),
    ]  # fmt: skip
    return [
        ShellProfile(name, [str(path), *args], icon=icon)
        for name, icon, path, args in candidates
        if path and Path(path).exists()
    ]


def _wsl_distributions() -> list[str]:
    """Installed distributions. Read from the registry: running wsl.exe is slow."""
    names = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _LXSS_KEY) as root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                        names.append(winreg.QueryValueEx(key, "DistributionName")[0])
                except OSError:
                    continue  # Not a distribution, or one being installed.
    except OSError:
        return []  # WSL has never been set up.
    # Docker Desktop's own distributions have no shell to use.
    return sorted(name for name in names if not name.startswith("docker-desktop"))


def _git_folder() -> Path | None:
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, _GIT_KEY) as key:
                return Path(winreg.QueryValueEx(key, "InstallPath")[0])
        except OSError:
            continue
    return None
