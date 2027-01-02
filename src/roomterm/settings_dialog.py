"""Settings window: pages chosen in a sidebar. OK saves all of them.

To add a page, write a `SettingsPage` and list it in `SettingsDialog`.
"""

from __future__ import annotations

import os
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from roomterm import clicks, explorer_menu, i18n, settings, shortcuts, theme, toolbar
from roomterm.appearance import (
    MAX_FONT_SIZE,
    MAX_TAB_FONT_SIZE,
    MAX_TAB_HEIGHT,
    MAX_UI_FONT_SIZE,
    MIN_FONT_SIZE,
    MIN_TAB_HEIGHT,
    Appearance,
    TabStyle,
    load_appearance,
    monospaced_families,
    tab_positions,
    text_families,
)
from roomterm.i18n import tr
from roomterm.messages import report
from roomterm.native_frame import set_caption_color
from roomterm.open_request import DEFAULT_PLACE
from roomterm.profiles import ProfileSet, find_folder
from roomterm.scheme_list import STYLE_DELAY_MS, SchemeList
from roomterm.terminal_widget import TerminalPreview

# What PowerShell and common tools look like: prompt, colored output, all 16 colors.
_PREVIEW_TEXT = (
    "PS C:\\Dev> \x1b[93mgit\x1b[0m log \x1b[90m--oneline\x1b[0m\r\n"
    "\x1b[33m1a2b3c4 (\x1b[96mHEAD -> \x1b[92mmain\x1b[33m)\x1b[0m Add colors\r\n"
    "\x1b[32m+ added\x1b[0m  \x1b[31m- removed\x1b[0m  \x1b[34mfolder\x1b[0m\r\n"
    "\x1b[91merror\x1b[0m \x1b[93mwarning\x1b[0m \x1b[94minfo\x1b[0m\r\n"
    "\r\n"
    "ABC abc 0O 1lI {}[] => !=\r\n"
    "日本語 ひらがな カタカナ\r\n"
    "\r\n"
    + "".join(f"\x1b[{40 + n}m   " for n in range(8)) + "\x1b[0m\r\n"
    + "".join(f"\x1b[{100 + n}m   " for n in range(8)) + "\x1b[0m\r\n"
    "\r\n"
    "PS C:\\Dev> "
)  # fmt: skip


class SettingsPage(QWidget):
    title = ""

    def values(self) -> dict[str, Any]:
        """What to save, as keys and values of settings.json. Raises OSError if it is not
        usable."""
        return {}

    def save_elsewhere(self) -> None:
        """Save what is not in settings.json. Raises OSError on failure."""


class GeneralPage(SettingsPage):
    def __init__(self, profiles: ProfileSet) -> None:
        super().__init__()
        self.title = tr("General")
        self.language = QComboBox()
        for code, name in i18n.languages().items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(
            max(0, self.language.findData(i18n.saved_language()))
        )
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow(tr("Language"), self.language)
        form.addRow("", _note(tr("The language changes when RoomTerm is started again.")))
        self.default_shell = QComboBox()
        for profile in profiles.profiles:
            self.default_shell.addItem(theme.shell_icon(profile), profile.name)
        self.default_shell.setCurrentText(profiles.default.name)
        form.addRow(tr("Default shell"), self.default_shell)
        self.new_tab = QComboBox()
        self.new_tab.addItem(tr("Same shell as the current pane"), False)
        self.new_tab.addItem(tr("Default shell"), True)
        uses_default = settings.get(settings.NEW_TAB_USES_DEFAULT, False)
        self.new_tab.setCurrentIndex(self.new_tab.findData(uses_default))
        form.addRow(tr("New tab"), self.new_tab)
        form.addRow("", _note(tr("The default shell is also used when no pane is open. Splits "
                                 "use the shell of the current pane.")))  # fmt: skip
        self.initial_folder = QLineEdit(settings.get(settings.INITIAL_FOLDER, ""))
        self.initial_folder.setPlaceholderText(str(Path.home()))
        self.initial_folder.setClearButtonEnabled(True)
        browse = QPushButton(tr("Browse..."))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        form.addRow(tr("Initial folder"), _wide_row(self.initial_folder, browse))
        form.addRow("", _note(tr("New panes start in this folder, or in your home folder if none "
                                 "is set.")))  # fmt: skip
        # Not in settings.json: explorer-menu.bat can change it too.
        self._was_in_explorer = explorer_menu.is_added()
        self.in_explorer = QCheckBox(tr("\"Open in RoomTerm\" in the right-click menu of folders"))
        self.in_explorer.setChecked(self._was_in_explorer)
        form.addRow(tr("Explorer"), self.in_explorer)
        form.addRow("", _note(tr("In Windows 11, it is under \"Show more options\".")))
        self.folder_place = _choice(settings.get(settings.OPEN_FOLDER_IN, DEFAULT_PLACE), {
            "window": tr("New window"),
            "tab": tr("Tab of the active window"),
            "float": tr("Detached window of the active window"),
            "right": tr("Split right in the active window"),
            "down": tr("Split down in the active window"),
        })  # fmt: skip
        form.addRow(tr("Open folders in"), self.folder_place)
        form.addRow("", _note(tr("For folders from the menu of Explorer, and from the command "
                                 "roomterm, which can also choose another place.")))  # fmt: skip
        self.confirm_restart = QCheckBox(tr("Restart RoomTerm"))
        self.confirm_restart.setChecked(settings.get(settings.CONFIRM_RESTART, False))
        self.confirm_quit = QCheckBox(tr("Quit RoomTerm"))
        self.confirm_quit.setChecked(settings.get(settings.CONFIRM_QUIT, False))
        self.confirm_close = QCheckBox(tr("Close a window"))
        self.confirm_close.setChecked(settings.get(settings.CONFIRM_CLOSE, False))
        self.only_several = QCheckBox(tr("Only with more than one pane"))
        self.only_several.setChecked(settings.get(settings.CONFIRM_CLOSE_ONLY_SEVERAL, False))
        self.also_detached = QCheckBox(tr("Also detached windows"))
        self.also_detached.setChecked(settings.get(settings.CONFIRM_CLOSE_DETACHED, False))
        for box in (self.only_several, self.also_detached):
            box.setEnabled(self.confirm_close.isChecked())
            self.confirm_close.toggled.connect(box.setEnabled)
        form.addRow(tr("Always confirm"), _row(self.confirm_restart, self.confirm_quit))
        form.addRow("", _row(self.confirm_close, self.only_several, self.also_detached))
        form.addRow("", _note(tr("Otherwise, RoomTerm asks only while Claude Code is working. "
                                 "Closing the last window also quits.")))  # fmt: skip
        self.claude_input = QCheckBox(tr("Bring back the input after a restart"))
        self.claude_input.setChecked(settings.get(settings.RESTORE_CLAUDE_INPUT, False))
        form.addRow("Claude Code", self.claude_input)
        form.addRow("", _note(tr("Saves the text in the input box, or else the suggestion, "
                                 "which Tab accepts. Nothing is sent.")))  # fmt: skip

    def values(self) -> dict[str, Any]:
        return {
            i18n.LANGUAGE_SETTING: self.language.currentData(),
            settings.DEFAULT_SHELL: self.default_shell.currentText(),
            settings.NEW_TAB_USES_DEFAULT: self.new_tab.currentData(),
            settings.INITIAL_FOLDER: self._checked_folder(),
            settings.OPEN_FOLDER_IN: self.folder_place.currentData(),
            settings.CONFIRM_RESTART: self.confirm_restart.isChecked(),
            settings.CONFIRM_QUIT: self.confirm_quit.isChecked(),
            settings.CONFIRM_CLOSE: self.confirm_close.isChecked(),
            settings.CONFIRM_CLOSE_ONLY_SEVERAL: self.only_several.isChecked(),
            settings.CONFIRM_CLOSE_DETACHED: self.also_detached.isChecked(),
            settings.RESTORE_CLAUDE_INPUT: self.claude_input.isChecked(),
        }

    def save_elsewhere(self) -> None:
        # Unless changed here, it stays, also if it is for a RoomTerm in another folder.
        if self.in_explorer.isChecked() != self._was_in_explorer:
            explorer_menu.add() if self.in_explorer.isChecked() else explorer_menu.remove()
            self._was_in_explorer = self.in_explorer.isChecked()

    def _typed_folder(self) -> str:
        return self.initial_folder.text().strip(' "')  # Explorer copies paths with quotes.

    def _checked_folder(self) -> str:
        """Raises OSError if a folder was typed that does not exist."""
        folder = self._typed_folder()
        # The one saved before may be on a drive that is not there just now.
        if folder and self.initial_folder.isModified() and not find_folder(folder):
            message = tr("The initial folder was not found: {folder}")
            raise FileNotFoundError(message.format(folder=folder))
        return folder

    def _browse(self) -> None:
        start = find_folder(self._typed_folder()) or str(Path.home())
        if chosen := QFileDialog.getExistingDirectory(self, tr("Initial folder"), start):
            self.initial_folder.setText(os.path.normpath(chosen))


class AppearancePage(SettingsPage):
    """The colors, the interface and the tabs are tried on the windows while choosing. The
    rest is only shown in the preview until OK: another font size changes the number of
    columns, and the programs in the panes would draw everything anew each time."""

    style_changed = Signal()  # Something to try on the windows.

    def __init__(self, saved: Appearance) -> None:
        super().__init__()
        self.title = tr("Appearance")
        self._saved = saved

        self.schemes = SchemeList(saved.color_scheme)
        self.preview = TerminalPreview(saved, _PREVIEW_TEXT)

        self.font_family = _FontBox(monospaced_families(), saved.font_family)
        self.font_size = _NumberBox(MIN_FONT_SIZE, MAX_FONT_SIZE, saved.font_size, tr(" pt"))
        self.antialiasing = _choice(
            saved.antialiasing, {"grayscale": tr("Grayscale"), "cleartype": "ClearType"}
        )
        self.cursor_style = _choice(
            saved.cursor_style,
            {"block": tr("Block"), "bar": tr("Bar"), "underline": tr("Underline")},
        )
        self.cursor_blink = QCheckBox(tr("Blinking"))
        self.cursor_blink.setChecked(saved.cursor_blink)

        self.ui_font_family = _FontBox(text_families(), saved.ui_font_family, tr("Default"))
        self.ui_font_size = _NumberBox(
            MIN_FONT_SIZE, MAX_UI_FONT_SIZE, saved.ui_font_size, tr(" pt")
        )
        tabs = saved.tabs
        self.tab_font_family = _FontBox(
            text_families(), tabs.font_family, tr("Same as the interface")
        )
        self.tab_font_size = _NumberBox(
            MIN_FONT_SIZE, MAX_TAB_FONT_SIZE, tabs.font_size, tr(" pt")
        )
        self.tab_height = _NumberBox(MIN_TAB_HEIGHT, MAX_TAB_HEIGHT, tabs.height, tr(" px"))
        self.close_button = _choice(tabs.close_button, {
            "always": tr("Always"),
            "hover": tr("Only under the mouse pointer"),
            "never": tr("Never"),
        })  # fmt: skip
        self.tab_position = _choice(tabs.position, tab_positions())
        self.tab_position.setToolTip(tr("Panes can have another one: see the context menu of "
                                        "their tabs, or of the tab list."))  # fmt: skip
        self.tab_list = QCheckBox(tr("Show the tab list"))
        self.tab_list.setChecked(tabs.has_list)
        # Without tabs, it is what shows and moves the panes. It can be turned off again.
        self.tab_position.currentIndexChanged.connect(
            lambda: self.tab_position.currentData() == "none" and self.tab_list.setChecked(True)
        )
        self.outline = QCheckBox(tr("Draw a line around it"))
        self.outline.setChecked(saved.has_outline)
        self.outline.setToolTip(tr("Only in windows that show more than one pane."))
        self.close_button.setToolTip(tr("Tabs can also be closed from their context menu or "
                                        "with the keyboard shortcut."))  # fmt: skip

        colors = QHBoxLayout()
        colors.setSpacing(12)
        colors.addWidget(self.schemes, 2)
        colors.addWidget(self.preview, 3)
        terminal = _group(tr("Terminal"), {
            tr("Font"): _wide_row(self.font_family, self.font_size),
            tr("Antialiasing"): _row(self.antialiasing),
            tr("Cursor"): _row(self.cursor_style, self.cursor_blink),
        })  # fmt: skip
        window = _group(tr("Window"), {
            tr("Interface font"): _wide_row(self.ui_font_family, self.ui_font_size),
            tr("Tabs"): _row(self.tab_position, self.tab_list),
            tr("Tab font"): _wide_row(self.tab_font_family, self.tab_font_size),
            tr("Tab height"): _row(self.tab_height),
            tr("Close button of tabs"): _row(self.close_button),
            tr("Current pane"): _row(self.outline),
        })  # fmt: skip
        groups = QHBoxLayout()
        groups.setSpacing(24)
        groups.addWidget(terminal, 4, Qt.AlignmentFlag.AlignTop)
        groups.addWidget(window, 5, Qt.AlignmentFlag.AlignTop)  # Its texts are longer.
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(_group_title(tr("Color scheme")))
        layout.addLayout(colors, 1)
        layout.addSpacing(6)
        layout.addLayout(groups)

        for changed in (
            self.schemes.currentRowChanged,
            self.ui_font_family.currentIndexChanged,
            self.ui_font_size.valueChanged,
            self.tab_font_family.currentIndexChanged,
            self.tab_font_size.valueChanged,
            self.tab_height.valueChanged,
            self.close_button.currentIndexChanged,
            self.tab_position.currentIndexChanged,
            self.tab_list.toggled,
            self.outline.toggled,
        ):
            changed.connect(lambda: self.style_changed.emit())
        for changed in (
            self.schemes.currentRowChanged,
            self.font_family.currentIndexChanged,
            self.font_size.valueChanged,
            self.antialiasing.currentIndexChanged,
            self.cursor_style.currentIndexChanged,
            self.cursor_blink.toggled,
        ):
            changed.connect(lambda: self.preview.set_appearance(self.chosen()))

    def style(self) -> Appearance:
        """What to try on the windows."""
        return replace(
            self._saved,
            color_scheme=self.schemes.scheme(),
            ui_font_family=self.ui_font_family.currentData(),
            ui_font_size=self.ui_font_size.value(),
            tabs=TabStyle(
                font_family=self.tab_font_family.currentData(),
                font_size=self.tab_font_size.value(),
                height=self.tab_height.value(),
                close_button=self.close_button.currentData(),
                position=self.tab_position.currentData(),
                has_list=self.tab_list.isChecked(),
            ),
            has_outline=self.outline.isChecked(),
        )

    def chosen(self) -> Appearance:
        return replace(
            self.style(),
            font_family=self.font_family.currentData(),
            font_size=self.font_size.value(),
            antialiasing=self.antialiasing.currentData(),
            cursor_style=self.cursor_style.currentData(),
            cursor_blink=self.cursor_blink.isChecked(),
        )

    def values(self) -> dict[str, Any]:
        return self.chosen().to_settings()


class ToolbarPage(SettingsPage):
    """Two lists, of the buttons in the toolbar and of the others, to drag them between."""

    changed = Signal(list)  # All buttons now chosen.

    def __init__(self, profiles: ProfileSet) -> None:
        super().__init__()
        self.title = tr("Toolbar")
        self._profiles = profiles
        self._texts = toolbar.texts(profiles)
        self._shells = {toolbar.shell_button(p.name): p for p in profiles.profiles}
        self.shown, self.others = _ButtonList(), _ButtonList()
        self.shown.dropped.connect(self._drop_on_toolbar)
        self.others.dropped.connect(self._drop_on_others)
        self.shown.itemDoubleClicked.connect(lambda: self._remove(self.shown.currentRow()))
        self.others.itemDoubleClicked.connect(lambda: self._add_current())
        reset = QPushButton(tr("Restore defaults"))
        reset.setAutoDefault(False)
        reset.clicked.connect(self._reset)

        lists = QHBoxLayout()
        lists.setSpacing(16)
        for title, view in (
            (tr("Toolbar, from left to right"), self.shown),
            (tr("Buttons to add"), self.others),
        ):
            column = QVBoxLayout()
            column.setSpacing(6)
            column.addWidget(_group_title(title))
            column.addWidget(view, 1)
            lists.addLayout(column, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(lists, 1)
        layout.addWidget(_note(tr(
            "Drag the buttons to move, add or remove them, or double-click them to add or "
            "remove them. What follows a flexible space is at the right. The shells are those "
            "found on this computer, and your own from data/profiles.json."
        )))  # fmt: skip
        layout.addLayout(_row(reset))
        self._show(toolbar.load(profiles))

    def buttons(self) -> list[str]:
        items = [self.shown.item(row) for row in range(self.shown.count())]
        return [item.data(Qt.ItemDataRole.UserRole) for item in items]

    def refresh_icons(self) -> None:
        """Take the icons from the theme again after it changed."""
        for view in (self.shown, self.others):
            for row in range(view.count()):
                item = view.item(row)
                item.setIcon(self._icon(item.data(Qt.ItemDataRole.UserRole)))

    def _icon(self, button: str) -> QIcon:
        if profile := self._shells.get(button):
            return theme.shell_icon(profile)
        return theme.icon(toolbar.icon_name(button)) if button in self._texts else QIcon()

    def _new_item(self, button: str) -> QListWidgetItem:
        item = QListWidgetItem(self._icon(button), self._texts.get(button, button))
        item.setData(Qt.ItemDataRole.UserRole, button)
        item.setSizeHint(QSize(0, 28))
        flags = Qt.ItemFlag  # Without the one for dropping: that goes between them.
        item.setFlags(flags.ItemIsEnabled | flags.ItemIsSelectable | flags.ItemIsDragEnabled)
        return item

    def _show(self, buttons: list[str]) -> None:
        self.shown.clear()
        for button in buttons:
            self._insert(self.shown.count(), button)
        self._show_others()

    def _insert(self, row: int, button: str) -> None:
        self.shown.insertItem(row, item := self._new_item(button))
        # Not installed just now: keeps its place unseen.
        item.setHidden(button not in self._texts)

    def _show_others(self) -> None:
        position = self.others.verticalScrollBar().value()
        self.others.clear()
        shown = self.buttons()
        for button in self._texts:
            if button in toolbar.GAPS or button not in shown:
                self.others.addItem(self._new_item(button))
        self.others.verticalScrollBar().setValue(position)

    def _drop_on_toolbar(self, source: QListWidget, row: int) -> None:
        button = source.currentItem().data(Qt.ItemDataRole.UserRole)
        if source is self.shown:
            old = self.shown.currentRow()
            self.shown.takeItem(old)
            row -= old < row
        self._add(button, row)

    def _drop_on_others(self, source: QListWidget, _row: int) -> None:
        if source is self.shown:
            self._remove(self.shown.currentRow())

    def _add_current(self) -> None:
        """Add it after the selected button, or else where the left part ends."""
        row = self.shown.currentRow() + 1
        if not row:
            buttons = [*self.buttons(), toolbar.SPACE]
            row = buttons.index(toolbar.SPACE)
        self._add(self.others.currentItem().data(Qt.ItemDataRole.UserRole), row)

    def _add(self, button: str, row: int) -> None:
        self._insert(row, button)
        self.shown.setCurrentRow(row)
        self._show_others()
        self.changed.emit(self.buttons())

    def _remove(self, row: int) -> None:
        self.shown.takeItem(row)
        self._show_others()
        self.changed.emit(self.buttons())

    def _reset(self) -> None:
        self._show(toolbar.default(self._profiles))
        self.changed.emit(self.buttons())

    def values(self) -> dict[str, Any]:
        return toolbar.to_settings(self.buttons(), self._profiles)


class _ButtonList(QListWidget):
    dropped = Signal(QListWidget, int)  # Where its current item comes from, and to which row.

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("buttons")
        self.setIconSize(QSize(16, 16))
        self.setDragDropMode(QListWidget.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def supportedDropActions(self) -> Qt.DropAction:
        return Qt.DropAction.MoveAction | Qt.DropAction.CopyAction

    def dropEvent(self, event) -> None:
        """Leaves it to the page: the library would make another item, without the flags."""
        source = event.source()
        if not isinstance(source, _ButtonList):
            return
        position = event.position().toPoint()
        at, row = self.indexAt(position), self.count()
        if at.isValid():
            row = at.row() + (position.y() > self.visualRect(at).center().y())
        # Else the source would remove its item, which is done already.
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.stopAutoScroll()
        self.setState(self.State.NoState)  # Hides the mark where it would be dropped.
        self.viewport().update()
        self.dropped.emit(source, row)


class ShortcutsPage(SettingsPage):
    def __init__(self) -> None:
        super().__init__()
        self.title = tr("Shortcuts")
        self._keys = shortcuts.load()
        self._texts = {c.id: c.text.rstrip(".") for c in shortcuts.commands()}
        self.edits: dict[str, QKeySequenceEdit] = {}
        form = QFormLayout()
        for command, text in self._texts.items():
            edit = QKeySequenceEdit(self._keys[command])
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setFixedWidth(220)
            edit.keySequenceChanged.connect(partial(self._change, command))
            self.edits[command] = edit
            form.addRow(text, edit)
        self.message = _note("")
        reset = QPushButton(tr("Restore defaults"))
        reset.setAutoDefault(False)
        reset.clicked.connect(self._reset)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_note(tr("Click a field and press the keys. Programs in the "
                                  "terminal no longer get keys that are set here.")))  # fmt: skip
        fields = QWidget()
        fields.setLayout(form)
        form.setContentsMargins(0, 0, 0, 0)
        scroll_area = QScrollArea()
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_area.setWidgetResizable(True)
        scroll_area.setWidget(fields)
        layout.addWidget(scroll_area, 1)
        layout.addWidget(self.message)
        layout.addLayout(_row(reset))

    def _change(self, command: str, keys: QKeySequence) -> None:
        if keys == self._keys[command]:
            return
        message = shortcuts.problem(keys)
        if message:
            keys = self._keys[command]
        elif not keys.isEmpty():
            for other, used in self._keys.items():
                if used == keys:
                    self._set(other, QKeySequence())
                    message = tr("{keys} was taken from \"{command}\".").format(
                        keys=keys.toString(), command=self._texts[other]
                    )
        self._set(command, keys)
        self.message.setText(message or "")

    def _set(self, command: str, keys: QKeySequence) -> None:
        self._keys[command] = keys
        self.edits[command].setKeySequence(keys)

    def _reset(self) -> None:
        for command in shortcuts.commands():
            self._set(command.id, QKeySequence(command.default))
        self.message.setText("")

    def values(self) -> dict[str, Any]:
        return shortcuts.to_settings(self._keys)


class MousePage(SettingsPage):
    def __init__(self) -> None:
        super().__init__()
        self.title = tr("Mouse")
        chosen, texts = clicks.load(), clicks.action_texts()
        self.actions: dict[str, QComboBox] = {}
        form = QFormLayout()
        for click in clicks.clicks():
            box = self.actions[click.id] = QComboBox()
            for action in click.actions:
                box.addItem(texts[action], action)
            box.setCurrentIndex(box.findData(chosen[click.id]))
            form.addRow(click.text, _row(box))
        width = max(box.sizeHint().width() for box in self.actions.values())
        for box in self.actions.values():
            box.setMinimumWidth(width)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        layout.addWidget(_note(tr("Beside the tabs is the free part of a tab bar. In a window "
                                  "without panes, it is the whole window.")))  # fmt: skip
        layout.addStretch(1)

    def values(self) -> dict[str, Any]:
        return clicks.to_settings({c: box.currentData() for c, box in self.actions.items()})


class SettingsDialog(QDialog):
    # An Appearance to be shown until the dialog closes; it is not saved yet.
    style_chosen = Signal(object)
    toolbar_chosen = Signal(list)  # Likewise, its buttons.

    def __init__(self, parent: QWidget, profiles: ProfileSet) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Settings"))
        self.resize(900, 600)

        self._look = AppearancePage(load_appearance())
        # Restyling the window takes a moment: not for each row passed by a held key.
        self._style_timer = QTimer(self, singleShot=True, interval=STYLE_DELAY_MS)
        self._style_timer.timeout.connect(self._choose_style)
        self._look.style_changed.connect(self._style_timer.start)
        self._toolbar = ToolbarPage(profiles)
        self._toolbar.changed.connect(self.toolbar_chosen)
        self.pages: list[SettingsPage] = [
            GeneralPage(profiles),
            self._look,
            self._toolbar,
            ShortcutsPage(),
            MousePage(),
        ]
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        stack = QStackedWidget()
        for page in self.pages:
            # A fixed height: Qt may place the rows before the style's padding applies,
            # and they would overlap.
            QListWidgetItem(page.title, self.sidebar).setSizeHint(QSize(0, 36))
            stack.addWidget(self._with_heading(page))
        self._fit_sidebar()
        self.sidebar.currentRowChanged.connect(stack.setCurrentIndex)
        self.sidebar.setCurrentRow(0)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        content = QVBoxLayout()
        content.setContentsMargins(20, 16, 20, 16)
        content.addWidget(stack, 1)
        content.addSpacing(12)
        content.addWidget(buttons)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addLayout(content, 1)
        self._color_caption()

    def show_toolbar_page(self) -> None:
        self.sidebar.setCurrentRow(self.pages.index(self._toolbar))

    def _fit_sidebar(self) -> None:
        """Make room for the titles in the interface font."""
        metrics = QFontMetrics(QApplication.font())
        widest = max(metrics.horizontalAdvance(page.title) for page in self.pages)
        self.sidebar.setFixedWidth(max(150, widest + 50))  # With the style's padding.

    def _color_caption(self) -> None:
        set_caption_color(int(self.winId()), theme.colors().chrome)

    def _choose_style(self) -> None:
        self.style_chosen.emit(self._look.style())
        self._toolbar.refresh_icons()
        self._fit_sidebar()
        self._color_caption()

    def done(self, result: int) -> None:
        self._style_timer.stop()
        super().done(result)

    def accept(self) -> None:
        values: dict[str, Any] = {}
        try:
            for page in self.pages:
                values |= page.values()
                page.save_elsewhere()
        except OSError as error:
            _report_unsaved(self, error)
            return
        if save_settings(self, values):
            super().accept()

    @staticmethod
    def _with_heading(page: SettingsPage) -> QWidget:
        widget = QWidget()
        heading = QLabel(page.title)
        heading.setObjectName("heading")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(heading)
        layout.addWidget(page, 1)
        return widget


def save_settings(parent: QWidget, values: dict[str, Any]) -> bool:
    """Tells the user if it fails."""
    try:
        settings.update(values)
    except OSError as error:
        _report_unsaved(parent, error)
        return False
    return True


def _report_unsaved(parent: QWidget, error: OSError) -> None:
    report(parent, tr("The settings could not be saved:\n{error}"), error)


class _NumberBox(QSpinBox):
    def __init__(self, minimum: int, maximum: int, value: int, suffix: str) -> None:
        super().__init__()
        self.setRange(minimum, maximum)
        self.setSuffix(suffix)
        self.setValue(value)

    def sizeHint(self) -> QSize:
        """With room for the text in larger fonts, which the style of Windows 11 has not."""
        hint = super().sizeHint()
        digits = "0" * len(str(self.maximum()))  # The same for all with as many.
        text = f"{digits}{self.suffix()}"
        buttons = 2 * hint.height()
        width = self.fontMetrics().horizontalAdvance(text) + buttons + 16
        return QSize(max(hint.width(), width), hint.height())


def _choice(saved: str, texts: dict[str, str]) -> QComboBox:
    """A choice of the values, each shown as its text."""
    box = QComboBox()
    _fill(box, saved, texts)
    return box


def _fill(box: QComboBox, saved: str, texts: dict[str, str]) -> None:
    for value, text in texts.items():
        box.addItem(text, value)
    box.setCurrentIndex(box.findData(saved))


class _FontBox(QComboBox):
    """A choice of fonts. The text `default`, if any, comes first and has the data ""."""

    def __init__(self, families: list[str], saved: str, default: str = "") -> None:
        super().__init__()
        if saved and saved not in families:
            families = [saved, *families]
        names = {family: family for family in families}
        _fill(self, saved, {"": default, **names} if default else names)
        # As wide as there is room, not as the longest name.
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(10)

    def showPopup(self) -> None:
        view = self.view()  # With room for the longest name.
        scroll_bar = view.verticalScrollBar().sizeHint().width()
        view.setMinimumWidth(view.sizeHintForColumn(0) + scroll_bar)
        super().showPopup()


def _group_title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("group")
    return label


def _group(title: str, rows: dict[str, QHBoxLayout]) -> QWidget:
    """Settings under a title, by their labels."""
    group = QWidget()
    form = QFormLayout(group)
    form.setContentsMargins(0, 0, 0, 0)
    form.setSpacing(6)
    form.addRow(_group_title(title))
    for label, row in rows.items():
        form.addRow(label, row)
    return group


def _wide_row(box: QWidget, *others: QWidget) -> QHBoxLayout:
    """The box takes all the room that the others leave."""
    layout = QHBoxLayout()
    layout.setSpacing(6)
    layout.addWidget(box, 1)
    for widget in others:
        layout.addWidget(widget)
    return layout


def _row(*widgets: QWidget) -> QHBoxLayout:
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch(1)
    return layout


class _Note(QLabel):
    """Says how high it is only for a given width: a form would otherwise leave room for
    the text wrapped much sooner."""

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self.fontMetrics().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), self.fontMetrics().height())


def _note(text: str) -> QLabel:
    label = _Note(text)
    label.setObjectName("note")
    label.setWordWrap(True)
    return label
