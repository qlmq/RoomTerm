"""Session manager: the open windows, the named sessions and the automatic ones."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from roomterm import session_library as library
from roomterm import theme
from roomterm.i18n import tr
from roomterm.main_window import MainWindow
from roomterm.native_frame import set_caption_color
from roomterm.session_library import KeptSession
from roomterm.session_store import SavedPane, SavedWindow

if TYPE_CHECKING:
    from roomterm.window_manager import WindowManager

_ENTRY = Qt.ItemDataRole.UserRole  # A MainWindow or KeptSession.
_TEXT = Qt.ItemDataRole.UserRole + 1  # What the search looks at.
_NAMES_SHOWN = 3


class SessionDialog(QDialog):
    def __init__(self, parent: QWidget, manager: WindowManager) -> None:
        super().__init__(parent)
        self._manager = manager
        self.setWindowTitle(tr("Sessions"))
        self.resize(720, 520)

        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search by name, tab or folder"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.tree = QTreeWidget()
        self.tree.setObjectName("sessions")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._update_buttons)
        self.tree.itemActivated.connect(lambda: self.open_current())

        self.open_button = QPushButton()
        self.open_button.setDefault(True)
        self.name_button = QPushButton()
        self.save_all_button = QPushButton(tr("Save all windows..."))
        self.save_all_button.setEnabled(any(window.terminals() for window in manager.windows))
        self.delete_button = QPushButton(tr("Delete"))
        close_button = QPushButton(tr("Close"))
        self.open_button.clicked.connect(self.open_current)
        self.name_button.clicked.connect(self.name_current)
        self.save_all_button.clicked.connect(self.save_all)
        self.delete_button.clicked.connect(self.delete_current)
        close_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        for button in (self.name_button, self.delete_button, self.save_all_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        close_button.setAutoDefault(False)
        buttons.addStretch(1)
        buttons.addWidget(self.open_button)
        buttons.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(self.search)
        layout.addWidget(self.tree, 1)
        layout.addLayout(buttons)
        self._fill(select=manager.windows[-1])
        set_caption_color(int(self.winId()), theme.colors().chrome)

    def current(self) -> MainWindow | KeptSession | None:
        """What is selected, also when that is one of its panes."""
        item = self.tree.currentItem()
        while item and item.data(0, _ENTRY) is None:
            item = item.parent()
        return item.data(0, _ENTRY) if item else None

    def open_current(self) -> None:
        entry = self.current()
        if entry is None:
            return
        self.accept()  # First: while open, it keeps the windows from being activated.
        if isinstance(entry, MainWindow):
            self._manager.bring_to_front(entry)
        else:
            self._manager.open_session(entry)

    def name_current(self) -> None:
        entry = self.current()
        if entry is None:
            return
        kept = self._kept(entry)
        name = self._ask_name(kept.name if kept else "")
        if not name:
            return
        if kept:
            self._try(lambda: self._manager.rename_session(kept.id, name))
        else:
            self._try(lambda: self._manager.name_window(entry, name))
        self._fill(select=entry)

    def save_all(self) -> None:
        """Save all windows together. With the name of a saved session, replaces that."""
        kept = self._kept(self._manager.windows[-1])
        name = self._ask_name(kept.name if kept and len(kept.windows) > 1 else "")
        if not name:
            return
        named = (s for s in self._manager.library.sessions() if s.kind == library.NAMED)
        same = next((session for session in named if session.name == name), None)
        message = tr("Replace the session \"{name}\" with the windows open now?")
        if same and not self._confirm(message.format(name=name)):
            return
        session = self._try(lambda: self._manager.save_all(name, same))
        self._fill(select=session)

    def delete_current(self) -> None:
        entry = self.current()
        if not isinstance(entry, KeptSession):
            return
        if entry.kind == library.NAMED:
            message = tr("Delete the session \"{name}\"?").format(name=entry.name)
            if not self._confirm(message):
                return
        self._try(lambda: self._manager.delete_session(entry.id))
        self._fill()

    def _ask_name(self, name: str) -> str:
        """Empty if canceled."""
        name, accepted = QInputDialog.getText(
            self, "RoomTerm", tr("Name of the session:"), text=name
        )
        return name.strip() if accepted else ""

    def _confirm(self, question: str) -> bool:
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "RoomTerm", question, buttons.Yes | buttons.No, buttons.No
        )
        return answer == buttons.Yes

    def _try[T](self, change: Callable[[], T]) -> T | None:
        try:
            return change()
        except OSError as error:
            message = tr("The session could not be changed:\n{error}").format(error=error)
            QMessageBox.warning(self, "RoomTerm", message)
            return None

    def _kept(self, entry: MainWindow | KeptSession) -> KeptSession | None:
        """The session itself, or the named one the window belongs to."""
        if isinstance(entry, KeptSession):
            return entry
        return self._manager.library.get(entry.session) if entry.session else None

    def _fill(self, select: MainWindow | KeptSession | None = None) -> None:
        self.tree.clear()
        manager = self._manager
        busy = manager.panes_with_busy_claude()
        opened = self._section(tr("Open windows"))
        for window, state in reversed(list(zip(manager.windows, manager.states()))):
            working = {dock.objectName() for owner, dock in busy if owner is window}
            details = tr("Claude Code is working") if working else ""
            # Named as in the taskbar.
            self._add(opened, window, window.shown_name, details, [state], working)
        sessions = manager.library.sessions()
        named = self._section(tr("Saved sessions"))
        automatic = self._section(tr("Saved automatically"))
        kinds = {
            library.REGULAR: tr("Regularly"),
            library.WINDOW_CLOSED: tr("Window closed"),
            library.EXIT: tr("On exit"),
        }
        for session in sessions:
            time = f"{session.saved_at:%Y-%m-%d %H:%M}"
            is_named = session.kind == library.NAMED
            details = [] if is_named else [kinds[session.kind]]
            if (count := len(session.windows)) > 1:
                details.append(tr("{count} windows").format(count=count))
            self._add(
                named if is_named else automatic, session, session.name,
                "   ".join([*details, time]), session.windows,
            )  # fmt: skip
        self._filter()
        self._select(select)

    def _section(self, title: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(self.tree, [title])
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setFirstColumnSpanned(True)
        item.setSizeHint(0, QSize(0, 32))
        font = item.font(0)
        font.setBold(True)
        item.setFont(0, font)
        item.setExpanded(True)
        return item

    def _add(
        self,
        section: QTreeWidgetItem,
        entry: MainWindow | KeptSession,
        name: str,
        details: str,
        windows: list[SavedWindow],
        working: set[str] = frozenset(),
    ) -> None:
        panes = [pane for window in windows for pane in window.panes]
        item = QTreeWidgetItem(section, [name or _summary(windows), details])
        item.setData(0, _ENTRY, entry)
        item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        item.setSizeHint(0, QSize(0, 28))
        profiles = self._manager.profiles
        for pane in panes:
            text = f"{pane.title} — {pane.cwd}" if pane.cwd else pane.title
            note = "Claude Code" if pane.command else ""
            if pane.id in working:
                note = tr("Claude Code is working")
            child = QTreeWidgetItem(item, [text, note])
            child.setIcon(0, theme.shell_icon(profiles.find(pane.profile)))
            child.setSizeHint(0, QSize(0, 26))
        texts = [item.text(0), *(window.name for window in windows)]
        texts += (item.child(n).text(0) for n in range(item.childCount()))
        item.setData(0, _TEXT, "\n".join(texts).casefold())

    def _entries(self) -> list[QTreeWidgetItem]:
        sections = [self.tree.topLevelItem(n) for n in range(self.tree.topLevelItemCount())]
        return [section.child(n) for section in sections for n in range(section.childCount())]

    def _filter(self) -> None:
        words = self.search.text().casefold().split()
        for item in self._entries():
            text = item.data(0, _TEXT)
            item.setHidden(not all(word in text for word in words))
        for n in range(self.tree.topLevelItemCount()):
            section = self.tree.topLevelItem(n)
            children = [section.child(row) for row in range(section.childCount())]
            section.setHidden(all(child.isHidden() for child in children))
        current = self.tree.currentItem()
        if words and (current is None or current.isHidden()):
            self._select(None)

    def _select(self, entry: MainWindow | KeptSession | None) -> None:
        """Select the entry, or the first one shown."""
        shown = [item for item in self._entries() if not item.isHidden()]
        key = _key(entry)
        same = [item for item in shown if key and _key(item.data(0, _ENTRY)) == key]
        self.tree.setCurrentItem(next(iter(same or shown), None))
        self._update_buttons()

    def _update_buttons(self) -> None:
        entry = self.current()
        is_window = isinstance(entry, MainWindow)
        is_named = bool(entry and (kept := self._kept(entry)) and kept.kind == library.NAMED)
        self.open_button.setText(tr("Switch to") if is_window else tr("Open"))
        self.name_button.setText(tr("Rename...") if is_named else tr("Save with a name..."))
        self.open_button.setEnabled(entry is not None)
        self.name_button.setEnabled(entry is not None)
        self.delete_button.setEnabled(isinstance(entry, KeptSession))


def _key(entry: MainWindow | KeptSession | None) -> object:
    return entry.id if isinstance(entry, KeptSession) else entry


def _summary(windows: list[SavedWindow]) -> str:
    """A name for an entry without one, made of the names of its windows or, for those
    without, of their panes."""
    names: dict[str, None] = {}
    for window in windows:
        found = [window.name] if window.name else map(_pane_name, window.panes)
        names |= dict.fromkeys(found)
    shown = ", ".join(list(names)[:_NAMES_SHOWN])
    return f"{shown}, ..." if len(names) > _NAMES_SHOWN else shown or tr("Empty window")


def _pane_name(pane: SavedPane) -> str:
    """The tab's name if the user chose it, or else the folder where that tells more."""
    is_automatic = re.fullmatch(re.escape(pane.profile) + r"( \(\d+\))?", pane.title)
    if is_automatic and pane.cwd and pane.cwd != str(Path.home()):
        return PureWindowsPath(pane.cwd).name or pane.cwd
    return pane.title
