"""Settings window: pages chosen in a sidebar. OK saves all of them.

To add a page, write a `SettingsPage` and list it in `SettingsDialog`.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from roomterm import clicks, i18n, settings, shortcuts, theme
from roomterm.appearance import (
    COLOR_SCHEMES,
    MAX_FONT_SIZE,
    MAX_TAB_FONT_SIZE,
    MAX_TAB_HEIGHT,
    MAX_UI_FONT_SIZE,
    MIN_FONT_SIZE,
    MIN_TAB_HEIGHT,
    Appearance,
    TabStyle,
    is_dark,
    load_appearance,
    monospaced_families,
    text_families,
)
from roomterm.i18n import tr
from roomterm.native_frame import set_caption_color
from roomterm.profiles import ProfileSet
from roomterm.terminal_widget import TerminalPreview


STYLE_DELAY_MS = 80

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
    changed = Signal()  # Only of the pages with a part of the `Appearance`.

    def values(self) -> dict[str, Any]:
        """What to save, as keys and values of settings.json, besides the `Appearance`."""
        return {}

    def applied_to(self, appearance: Appearance) -> Appearance:
        """`appearance` with what is chosen on this page."""
        return appearance


class GeneralPage(SettingsPage):
    def __init__(self) -> None:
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
        self.confirm_restart = QCheckBox(tr("Restart RoomTerm"))
        self.confirm_restart.setChecked(settings.get(settings.CONFIRM_RESTART, False))
        self.confirm_quit = QCheckBox(tr("Quit RoomTerm"))
        self.confirm_quit.setChecked(settings.get(settings.CONFIRM_QUIT, False))
        form.addRow(tr("Always confirm"), _row(self.confirm_restart, self.confirm_quit))
        form.addRow("", _note(tr("Otherwise, RoomTerm asks only while Claude Code is working. "
                                 "Closing the last window also quits.")))  # fmt: skip

    def values(self) -> dict[str, Any]:
        return {
            i18n.LANGUAGE_SETTING: self.language.currentData(),
            settings.CONFIRM_RESTART: self.confirm_restart.isChecked(),
            settings.CONFIRM_QUIT: self.confirm_quit.isChecked(),
        }


class AppearancePage(SettingsPage):
    """What is tried on the windows while choosing."""

    def __init__(self, saved: Appearance) -> None:
        super().__init__()
        self.title = tr("Appearance")

        self.ui_font_family = _text_font_box(saved.ui_font_family, tr("Default"))
        self.ui_font_size = _NumberBox(
            MIN_FONT_SIZE, MAX_UI_FONT_SIZE, saved.ui_font_size, tr(" pt")
        )
        tabs = saved.tabs
        self.tab_font_family = _text_font_box(tabs.font_family, tr("Same as the interface"))
        self.tab_font_size = _NumberBox(
            MIN_FONT_SIZE, MAX_TAB_FONT_SIZE, tabs.font_size, tr(" pt")
        )
        self.tab_height = _NumberBox(MIN_TAB_HEIGHT, MAX_TAB_HEIGHT, tabs.height, tr(" px"))
        self.close_button = QComboBox()
        for text, mode in (
            (tr("Always"), "always"),
            (tr("Only under the mouse pointer"), "hover"),
            (tr("Never"), "never"),
        ):
            self.close_button.addItem(text, mode)
        self.close_button.setCurrentIndex(self.close_button.findData(tabs.close_button))
        self.close_button.setToolTip(tr("Tabs can also be closed from their context menu or "
                                        "with the keyboard shortcut."))  # fmt: skip

        self.schemes = QListWidget()
        self.schemes.setObjectName("schemes")
        self.schemes.setIconSize(theme.SCHEME_ICON_SIZE)
        self._add_schemes(tr("Dark"), [n for n in COLOR_SCHEMES if is_dark(n)])
        self._add_schemes(tr("Light"), [n for n in COLOR_SCHEMES if not is_dark(n)])
        for row in range(self.schemes.count()):
            if self.schemes.item(row).data(Qt.ItemDataRole.UserRole) == saved.color_scheme:
                self.schemes.setCurrentRow(row)
        self.preview = TerminalPreview(saved, _PREVIEW_TEXT)

        form = QFormLayout()
        form.addRow(tr("Interface font"), _row(self.ui_font_family, self.ui_font_size))
        form.addRow(tr("Tab font"), _row(self.tab_font_family, self.tab_font_size))
        form.addRow(tr("Tab height"), _row(self.tab_height))
        form.addRow(tr("Close button of tabs"), _row(self.close_button))
        colors = QHBoxLayout()
        colors.setSpacing(12)
        colors.addWidget(self.schemes, 2)
        colors.addWidget(self.preview, 3)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        layout.addSpacing(8)
        layout.addWidget(QLabel(tr("Color scheme")))
        layout.addLayout(colors, 1)

        for changed in (
            self.ui_font_family.currentIndexChanged,
            self.ui_font_size.valueChanged,
            self.tab_font_family.currentIndexChanged,
            self.tab_font_size.valueChanged,
            self.tab_height.valueChanged,
            self.close_button.currentIndexChanged,
            self.schemes.currentRowChanged,
        ):
            changed.connect(lambda: self.changed.emit())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.schemes.scrollToItem(
            self.schemes.currentItem(), QListWidget.ScrollHint.PositionAtCenter
        )

    def _add_schemes(self, heading: str, names: list[str]) -> None:
        QListWidgetItem(heading, self.schemes).setFlags(Qt.ItemFlag.NoItemFlags)
        default = Appearance().color_scheme
        for name in sorted(names, key=lambda name: (name != default, name)):
            text = tr("{name} (default)").format(name=name) if name == default else name
            item = QListWidgetItem(theme.scheme_icon(COLOR_SCHEMES[name]), text, self.schemes)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setSizeHint(QSize(0, 28))

    def applied_to(self, appearance: Appearance) -> Appearance:
        return replace(
            appearance,
            color_scheme=self.schemes.currentItem().data(Qt.ItemDataRole.UserRole),
            ui_font_family=self.ui_font_family.currentData(),
            ui_font_size=self.ui_font_size.value(),
            tabs=TabStyle(
                font_family=self.tab_font_family.currentData(),
                font_size=self.tab_font_size.value(),
                height=self.tab_height.value(),
                close_button=self.close_button.currentData(),
            ),
        )


class TerminalPage(SettingsPage):
    """What is only shown in the preview until OK."""

    def __init__(self, saved: Appearance) -> None:
        super().__init__()
        self.title = tr("Terminal")

        self.font_family = QComboBox()
        families = monospaced_families()
        if saved.font_family not in families:
            families.insert(0, saved.font_family)
        self.font_family.addItems(families)
        self.font_family.setCurrentText(saved.font_family)
        self.font_size = _NumberBox(MIN_FONT_SIZE, MAX_FONT_SIZE, saved.font_size, tr(" pt"))
        self.antialiasing = QComboBox()
        self.antialiasing.addItem(tr("Grayscale"), "grayscale")
        self.antialiasing.addItem("ClearType", "cleartype")
        self.antialiasing.setCurrentIndex(self.antialiasing.findData(saved.antialiasing))
        self.cursor_style = QComboBox()
        for text, style in (
            (tr("Block"), "block"),
            (tr("Bar"), "bar"),
            (tr("Underline"), "underline"),
        ):
            self.cursor_style.addItem(text, style)
        self.cursor_style.setCurrentIndex(self.cursor_style.findData(saved.cursor_style))
        self.cursor_blink = QCheckBox(tr("Blinking"))
        self.cursor_blink.setChecked(saved.cursor_blink)
        self.preview = TerminalPreview(saved, _PREVIEW_TEXT)

        form = QFormLayout()
        form.addRow(tr("Font"), _row(self.font_family, self.font_size))
        form.addRow(tr("Antialiasing"), _row(self.antialiasing))
        form.addRow(tr("Cursor"), _row(self.cursor_style, self.cursor_blink))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        layout.addSpacing(8)
        layout.addWidget(self.preview, 1)

        for changed in (
            self.font_family.currentTextChanged,
            self.font_size.valueChanged,
            self.antialiasing.currentIndexChanged,
            self.cursor_style.currentIndexChanged,
            self.cursor_blink.toggled,
        ):
            changed.connect(lambda: self.changed.emit())

    def applied_to(self, appearance: Appearance) -> Appearance:
        return replace(
            appearance,
            font_family=self.font_family.currentText(),
            font_size=self.font_size.value(),
            antialiasing=self.antialiasing.currentData(),
            cursor_style=self.cursor_style.currentData(),
            cursor_blink=self.cursor_blink.isChecked(),
        )


class ShellsPage(SettingsPage):
    def __init__(self, profiles: ProfileSet) -> None:
        super().__init__()
        self.title = tr("Shells")
        self.default = QComboBox()
        self.new_tab = QComboBox()
        self.new_tab.addItem(tr("Same shell as the current pane"), False)
        self.new_tab.addItem(tr("Default shell"), True)
        uses_default = settings.get(settings.NEW_TAB_USES_DEFAULT, False)
        self.new_tab.setCurrentIndex(self.new_tab.findData(uses_default))
        self.toolbar = QListWidget()
        self.toolbar.setIconSize(QSize(16, 16))
        self.toolbar.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        hidden = settings.get(settings.HIDDEN_SHELLS, [])
        for profile in profiles.profiles:
            icon = theme.shell_icon(profile)
            self.default.addItem(icon, profile.name)
            item = QListWidgetItem(icon, profile.name, self.toolbar)
            flags = Qt.ItemFlag
            item.setFlags(
                flags.ItemIsEnabled | flags.ItemIsSelectable
                | flags.ItemIsUserCheckable | flags.ItemIsDragEnabled
            )  # fmt: skip
            shown = profile.name not in hidden
            item.setCheckState(Qt.CheckState.Checked if shown else Qt.CheckState.Unchecked)
        self.default.setCurrentText(profiles.default.name)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.addRow(tr("Default shell"), self.default)
        form.addRow(tr("New tab"), self.new_tab)
        layout.addLayout(form)
        layout.addWidget(_note(tr("The default shell is also used when no pane is open. Splits "
                                  "use the shell of the current pane.")))  # fmt: skip
        layout.addSpacing(12)
        layout.addWidget(QLabel(tr("Show in the toolbar")))
        layout.addWidget(self.toolbar, 1)
        layout.addWidget(_note(tr("Shells found on this computer, and your own from "
                                  "data/profiles.json. Drag them to change the order.")))  # fmt: skip

    def values(self) -> dict[str, Any]:
        items = [self.toolbar.item(row) for row in range(self.toolbar.count())]
        listed = [item.text() for item in items]
        # Keep the choices for shells that are missing just now.
        order = listed + [n for n in settings.get(settings.SHELL_ORDER, []) if n not in listed]
        hidden = [n for n in settings.get(settings.HIDDEN_SHELLS, []) if n not in listed]
        hidden += [i.text() for i in items if i.checkState() == Qt.CheckState.Unchecked]
        return {
            settings.DEFAULT_SHELL: self.default.currentText(),
            settings.NEW_TAB_USES_DEFAULT: self.new_tab.currentData(),
            settings.SHELL_ORDER: order,
            settings.HIDDEN_SHELLS: hidden,
        }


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
        layout.addLayout(form)
        layout.addWidget(self.message)
        layout.addStretch(1)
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

    def __init__(self, parent: QWidget, profiles: ProfileSet) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Settings"))
        self.resize(860, 600)

        self._saved = load_appearance()
        self._look, terminal = AppearancePage(self._saved), TerminalPage(self._saved)
        # Restyling the window takes a moment: not for each row passed by a held key.
        self._style_timer = QTimer(self, singleShot=True, interval=STYLE_DELAY_MS)
        self._style_timer.timeout.connect(self._choose_style)
        self._look.changed.connect(self._style_timer.start)
        self._previews = [self._look.preview, terminal.preview]
        for page in (self._look, terminal):
            page.changed.connect(self._show_previews)
        self.pages: list[SettingsPage] = [
            GeneralPage(),
            self._look,
            terminal,
            ShellsPage(profiles),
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

    def _fit_sidebar(self) -> None:
        """Make room for the titles in the interface font."""
        metrics = QFontMetrics(QApplication.font())
        widest = max(metrics.horizontalAdvance(page.title) for page in self.pages)
        self.sidebar.setFixedWidth(max(150, widest + 50))  # With the style's padding.

    def _color_caption(self) -> None:
        set_caption_color(int(self.winId()), theme.colors().chrome)

    def appearance(self) -> Appearance:
        """All that is chosen."""
        appearance = self._saved
        for page in self.pages:
            appearance = page.applied_to(appearance)
        return appearance

    def _show_previews(self) -> None:
        for preview in self._previews:
            preview.set_appearance(self.appearance())

    def _choose_style(self) -> None:
        self.style_chosen.emit(self._look.applied_to(self._saved))
        self._fit_sidebar()
        self._color_caption()

    def done(self, result: int) -> None:
        self._style_timer.stop()
        super().done(result)

    def accept(self) -> None:
        values = self.appearance().to_settings()
        for page in self.pages:
            values |= page.values()
        try:
            settings.update(values)
        except OSError as error:
            message = tr("The settings could not be saved:\n{error}").format(error=error)
            QMessageBox.warning(self, "RoomTerm", message)
            return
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


class _NumberBox(QSpinBox):
    def __init__(self, minimum: int, maximum: int, value: int, suffix: str) -> None:
        super().__init__()
        self.setRange(minimum, maximum)
        self.setSuffix(suffix)
        self.setValue(value)

    def sizeHint(self) -> QSize:
        """With room for the text in larger fonts, which the style of Windows 11 has not."""
        hint = super().sizeHint()
        text = f"{self.maximum()}{self.suffix()}"
        buttons = 2 * hint.height()
        width = self.fontMetrics().horizontalAdvance(text) + buttons + 16
        return QSize(max(hint.width(), width), hint.height())


def _text_font_box(saved: str, default: str) -> QComboBox:
    """A choice of all fonts with letters; the first item, `default`, has the data ""."""
    box = QComboBox()
    box.addItem(default, "")
    families = text_families()
    if saved and saved not in families:
        families.insert(0, saved)
    for family in families:
        box.addItem(family, family)
    box.setCurrentIndex(box.findData(saved))
    return box


def _row(*widgets: QWidget) -> QHBoxLayout:
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch(1)
    return layout


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("note")
    label.setWordWrap(True)
    return label
