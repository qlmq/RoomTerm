"""Short messages and questions to the user."""

from __future__ import annotations

from PySide6.QtWidgets import QInputDialog, QMessageBox, QWidget

_TITLE = "RoomTerm"


def report(parent: QWidget, message: str, error: OSError) -> None:
    """`message` has a place for the `{error}`."""
    QMessageBox.warning(parent, _TITLE, message.format(error=error))


def confirm(parent: QWidget, question: str) -> bool:
    buttons = QMessageBox.StandardButton
    answer = QMessageBox.question(
        parent, _TITLE, question, buttons.Yes | buttons.No, buttons.No
    )
    return answer == buttons.Yes


def ask_text(parent: QWidget, label: str, text: str) -> str | None:
    """`text` is there to be changed. None if canceled."""
    text, is_accepted = QInputDialog.getText(parent, _TITLE, label, text=text)
    return text.strip() if is_accepted else None
