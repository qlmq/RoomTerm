"""The commands that can have a keyboard shortcut, and the keys chosen for them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeySequence

from roomterm import settings
from roomterm.i18n import tr

SETTING = "shortcuts"  # Command ID -> keys, for those that differ from the default.

# Handled in web/terminal.js.
_COPY_AND_PASTE = ("Ctrl+C", "Ctrl+V", "Ctrl+Shift+C", "Ctrl+Shift+V", "Shift+Ins")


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
        Command("rename_tab", tr("Rename tab...")),
        Command("new_window", tr("New window")),
        Command("rename_window", tr("Rename window...")),
        Command("sessions", tr("Sessions...")),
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
    saved = settings.get(SETTING, {})
    result: dict[str, QKeySequence] = {}
    for command in commands():
        keys = QKeySequence(command.default)
        own = saved.get(command.id)
        if isinstance(own, str) and not problem(QKeySequence(own)):
            keys = QKeySequence(own)
        # Keys with two meanings would do nothing.
        taken = not keys.isEmpty() and keys in result.values()
        result[command.id] = QKeySequence() if taken else keys
    return result


def to_settings(keys: dict[str, QKeySequence]) -> dict[str, dict[str, str]]:
    changed = {
        command.id: keys[command.id].toString()
        for command in commands()
        if keys[command.id] != QKeySequence(command.default)
    }
    return {SETTING: changed}


class ShortcutFilter(QObject):
    """Installed on a terminal, keeps it from claiming the keys of the commands.

    A web view takes some for itself, such as Ctrl+A, before Qt looks for shortcuts.
    """

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._keys: set[int] = set()

    def set_keys(self, keys: Iterable[QKeySequence]) -> None:
        self._keys = {each[0].toCombined() for each in keys if not each.isEmpty()}

    def eventFilter(self, _watched: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and event.keyCombination().toCombined() in self._keys
        ):
            event.ignore()
            return True
        return False
