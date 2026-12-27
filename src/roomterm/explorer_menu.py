"""Adds RoomTerm to the right-click menu of folders in Explorer, or removes it again.

Done by the settings window, or by explorer-menu.bat in the repository root. This is the
only thing RoomTerm stores outside of its own folder: for the user alone, in the registry.
"""

from __future__ import annotations

import subprocess
import sys
import winreg
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from roomterm import i18n
from roomterm.i18n import tr

# Folders, the free space of an open one, and drives.
KEYS = [
    rf"Software\Classes\{place}\shell\RoomTerm"
    for place in ("Directory", r"Directory\Background", "Drive")
]
_ICON = Path(__file__).with_name("icons") / "app.ico"


def command() -> str:
    """What Explorer runs, with the folder for %V."""
    program = Path(sys.executable).with_name("pythonw.exe")  # Without a console window.
    # -P: Python would otherwise import from the folder, whatever is in there. The dot
    # keeps the backslash of C:\ away from the quote, which it would escape.
    return subprocess.list2cmdline([str(program), "-P", "-m", "roomterm"]) + r' "%V\."'


def added_command(root: int = winreg.HKEY_CURRENT_USER) -> str | None:
    """None if it is not in the menu."""
    try:
        return winreg.QueryValue(root, KEYS[0] + r"\command")
    except FileNotFoundError:
        return None


def is_added() -> bool:
    """False also if it is there for a RoomTerm in another folder, or for this one before it
    was moved."""
    return (added_command() or "").casefold() == command().casefold()


def add(root: int = winreg.HKEY_CURRENT_USER) -> None:
    for name in KEYS:
        with winreg.CreateKey(root, name) as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ, tr("Open in RoomTerm"))
            winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, str(_ICON))
            winreg.SetValue(key, "command", winreg.REG_SZ, command())


def remove(root: int = winreg.HKEY_CURRENT_USER) -> None:
    for name in KEYS:
        for key in (name + r"\command", name):
            try:
                winreg.DeleteKey(root, key)
            except FileNotFoundError:
                pass


def main() -> None:
    _app = QCoreApplication([])  # For the translations.
    i18n.load(i18n.saved_language())
    entry = f'"{tr("Open in RoomTerm")}"'
    if is_added():
        if _confirm(f"Remove {entry} from the right-click menu of folders?"):
            remove()
            print("Removed.")
    elif _confirm(f"Add {entry} to the right-click menu of folders?"):
        add()
        print("Added. In Windows 11, it is under \"Show more options\".")


def _confirm(question: str) -> bool:
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


if __name__ == "__main__":
    main()
