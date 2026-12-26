"""The commands for keyboard shortcuts and the toolbar, and the keys chosen for them."""

from __future__ import annotations

import ctypes
from collections.abc import Collection
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence

from roomterm import settings
from roomterm.i18n import tr

SETTING = "shortcuts"  # Command ID -> keys, for those that differ from the default.

# Handled by TerminalView.
_COPY_AND_PASTE = ("Ctrl+C", "Ctrl+V", "Ctrl+Shift+C", "Ctrl+Shift+V", "Shift+Ins")

_VK_OEM_PLUS = 0xBB  # The key with the +, in every layout.
_MAPVK_VK_TO_CHAR = 2


@dataclass(frozen=True)
class Command:
    id: str
    text: str
    default: str = ""


def commands() -> list[Command]:
    return [
        Command("new_tab", tr("New tab"), "Ctrl+Shift+T"),
        Command("split_right", tr("Split right"), "Ctrl+Shift+D"),
        Command("split_down", tr("Split down"), "Ctrl+Shift+E"),
        Command("close_pane", tr("Close pane"), "Ctrl+Shift+W"),
        Command("close_others", tr("Close other tabs")),
        Command("close_group", tr("Close group")),
        Command("close_other_groups", tr("Close other groups")),
        Command("reopen_pane", tr("Reopen closed tab")),
        Command("rename_tab", tr("Rename tab...")),
        Command("move_tab", tr("Move tab to another window...")),
        Command("detach_tab", tr("Detach tab")),
        Command("detach_group", tr("Detach group")),
        Command("tab_list", tr("Show tab list"), "Ctrl+Shift+L"),
        Command("tab_position", tr("Tab position...")),
        Command("color_scheme", tr("Color scheme...")),
        # As in Windows Terminal.
        Command("zoom_in", tr("Increase font size"), "Ctrl++"),
        Command("zoom_out", tr("Decrease font size"), "Ctrl+-"),
        Command("zoom_reset", tr("Reset font size"), "Ctrl+0"),
        Command("new_window", tr("New window")),
        Command("rename_window", tr("Rename window...")),
        Command("sessions", tr("Sessions...")),
        Command("reopen_elevated", tr("Reopen window as administrator")),
        Command("settings", tr("Settings"), "Ctrl+,"),
        # Without a default, since pressing them by mistake ends every shell.
        Command("restart", tr("Restart RoomTerm")),
        Command("quit", tr("Quit RoomTerm")),
    ]


def problem(keys: QKeySequence) -> str | None:
    """Why the keys cannot be used, if so."""
    if keys.isEmpty():
        return None
    if keys.toString() in _COPY_AND_PASTE:
        return tr("{keys} is used for copying and pasting.").format(keys=keys.toString())
    modifiers = keys[0].keyboardModifiers()
    main = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
    is_function_key = Qt.Key.Key_F1 <= keys[0].key() <= Qt.Key.Key_F35
    if keys.count() > 1 or not (modifiers & main or is_function_key):
        return tr("Use a combination with Ctrl or Alt, or a function key.")
    return None


def load() -> dict[str, QKeySequence]:
    """The keys of every command; empty for those without."""
    chosen = {
        command: QKeySequence(keys)
        for command, keys in settings.get(SETTING, {}).items()
        if isinstance(keys, str) and not problem(QKeySequence(keys))
    }
    result: dict[str, QKeySequence] = {}
    # Keys with two meanings would do nothing. Those chosen by the user go before defaults,
    # which a later version may have added.
    for command in sorted(commands(), key=lambda command: command.id not in chosen):
        keys = chosen.get(command.id, QKeySequence(command.default))
        is_taken = not keys.isEmpty() and keys in result.values()
        result[command.id] = QKeySequence() if is_taken else keys
    return result


def alternatives(keys: QKeySequence, used: Collection[QKeySequence]) -> list[QKeySequence]:
    """The keys, and the same without Shift if they have a +, which many layouts have only
    with Shift. Not if that is one of the `used` ones."""
    text = keys.toString()
    if not text.endswith("++"):
        return [keys]
    sign = ctypes.windll.user32.MapVirtualKeyW(_VK_OEM_PLUS, _MAPVK_VK_TO_CHAR) & 0x7FFF
    plain = QKeySequence(text[:-1] + chr(sign)) if sign else QKeySequence()
    return [keys] if plain.isEmpty() or plain in used else [keys, plain]


def to_settings(keys: dict[str, QKeySequence]) -> dict[str, dict[str, str]]:
    changed = {
        command.id: keys[command.id].toString()
        for command in commands()
        if keys[command.id] != QKeySequence(command.default)
    }
    return {SETTING: changed}
