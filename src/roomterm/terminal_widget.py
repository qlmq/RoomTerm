"""The terminal pane, which connects a TerminalView to a PtySession, and the preview in
the settings."""

from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QPainter

from roomterm import ghostty_vt as vt, settings
from roomterm.appearance import Appearance
from roomterm.claude_input import INDENT, cells, find_empty, in_parts, read_input
from roomterm.conpty import ConPty
from roomterm.i18n import tr
from roomterm.profiles import ShellProfile
from roomterm.pty_session import PtySession
from roomterm.shell_integration import reported_folder, reporting_folder
from roomterm.terminal_view import TerminalView

# How long a program started by typing its command may take to show up.
COMMAND_GRACE_S = 30
# And how long its input box may take, before what was in it is given up.
_INPUT_GRACE_S = 120
# How long the box may take to show a draft put into it.
_DRAFT_GRACE_S = 15


class TerminalPreview(TerminalView):
    """Shows a fixed text in the appearance being chosen."""

    def __init__(self, appearance: Appearance, text: str) -> None:
        super().__init__(appearance, is_preview=True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.feed(text)


class TerminalWidget(TerminalView):
    """A terminal pane. Starting the console can take a while, so one can be made in
    advance; `run` then starts the shell. Disposing of it, whether or not it was used,
    must call shutdown()."""

    finished = Signal(int)

    def __init__(self, appearance: Appearance) -> None:
        super().__init__(appearance)
        self.profile: ShellProfile | None = None
        self.session: PtySession | None = None
        self.cwd: str | None = None  # Unknown until the shell tells it, if it does.
        self.last_use = 0  # More than that of the panes used before.
        # Of Claude Code running in it, as last seen, if it does. The pane's icon shows it.
        self.claude_status: str | None = None
        # Where the tabs of the pane's group are. Empty for that from the settings.
        self.tab_position = ""
        # To put into its input box once that shows up: the draft and the suggestion.
        self._saved_input: tuple[str | None, str | None] | None = None
        self._sent_draft, self._sent_at = "", 0.0
        self._suggestion = ""  # Shown in the box while that is empty; Tab accepts it.
        self._typed: str | None = None
        self._typed_at = 0.0
        self._console: ConPty | None = None
        try:
            self._console = ConPty(80, 24)  # Gets the size of the pane later.
        except OSError:
            pass  # The session tries again and reports the error.
        self.folder_told.connect(self._on_folder)

    def run(
        self, profile: ShellProfile, cwd: str | None = None, command: str | None = None,
        draft: str | None = None, suggestion: str | None = None,
    ) -> None:  # fmt: skip
        """Start the shell as soon as the pane has its size.

        `cwd` replaces the profile's folder; `command` is typed into the shell. `draft` and
        `suggestion` are for the input box of Claude Code, if that is what it starts.
        """
        self.profile = profile
        self.cwd = cwd
        started = reporting_folder(replace(profile, cwd=cwd) if cwd else profile)
        self.session = session = PtySession(started, self, self._console)
        if command:
            session.write(command + "\r")
            self._typed, self._typed_at = command, time.monotonic()
            if (draft or suggestion) and settings.get(settings.RESTORE_CLAUDE_INPUT, False):
                self._saved_input = draft, suggestion
        self._console = None
        self.typed.connect(session.write)
        self.resized.connect(session.resize)
        session.output.connect(self._on_output)
        session.exited.connect(self._on_exited)
        # Once the pane just added has been laid out.
        QTimer.singleShot(0, self, self._start)

    def pending_command(self) -> str | None:
        """The `command` given to `run`, while that may still be starting."""
        is_recent = time.monotonic() - self._typed_at < COMMAND_GRACE_S
        return self._typed if is_recent else None

    def set_claude_status(self, status: str | None) -> None:
        if status == "busy" or status is None:  # Another turn, or none any more.
            self._suggestion = self._sent_draft = ""
            self.update()
            if self.claude_status is not None:
                self._saved_input = None
        self.claude_status = status

    @Slot(str)
    def _on_folder(self, path: str) -> None:
        self.cwd = reported_folder(path) or self.cwd

    @Slot(str)
    def _on_output(self, text: str) -> None:
        self.feed(text)
        if self._saved_input:
            self._restore_input()
        self.session.acknowledge()

    # The input box of Claude Code

    def claude_input(self, can_suggest: bool) -> tuple[str | None, str | None]:
        """The draft and the suggestion in the input box of Claude Code, which runs here."""
        if self._saved_input:  # Not back in the box yet.
            return self._saved_input
        found = read_input(self.read_rows(), self.terminal.cols)
        if found is None:
            return None, None
        if found.text and not found.is_suggestion:
            return found.text, None
        if self._sent_draft and time.monotonic() - self._sent_at < _DRAFT_GRACE_S:
            return self._sent_draft, None
        return None, (found.text or self._suggestion or None) if can_suggest else None

    def _restore_input(self) -> None:
        if time.monotonic() - self._typed_at > _INPUT_GRACE_S:
            self._saved_input = None
            return
        if self.terminal.is_held or not self.terminal.tells_pastes:
            return
        found = read_input(self.read_rows(), self.terminal.cols)
        if found is None:
            return
        (draft, suggestion), self._saved_input = self._saved_input, None
        if found.text and not found.is_suggestion:
            return  # The user was faster.
        if draft:
            self._sent_draft, self._sent_at = draft, time.monotonic()
            for part in in_parts(draft):
                self.session.write(self.terminal.encode_paste(part))
        else:
            self._suggestion = suggestion
            self.update()

    def _hint(self) -> tuple[int, vt.Run] | None:
        """The suggestion as text in the input box, with the row, if it is to be seen."""
        if not self._suggestion or self._preedit or (y := find_empty(self._rows)) is None:
            return None
        start = column = INDENT
        ascii_text, others = "", []
        for character in " ".join(self._suggestion.split()):
            width = cells(character)
            if column + width > self.terminal.cols:
                break
            if character.isascii():
                ascii_text += character
            elif width:
                ascii_text += " " * width
                others.append((column, character, width))
            column += width
        fg, bg = self._foreground.rgb() & 0xFEFEFE, self.terminal.background
        faint = fg + (bg & 0xFEFEFE) >> 1  # As in ghostty_vt.
        return y, vt.Run(start, column, faint, bg, 0, ascii_text, tuple(others))

    def _paint_hint(self, painter: QPainter) -> None:
        if not (hint := self._hint()):
            return
        y, run = hint
        self._paint_run(painter, y, run)
        for drawn in self._rows[y].runs:
            if drawn.start == run.start and drawn.bg != run.bg:  # Claude Code's own cursor.
                self._paint_cell(painter, run.start, y, run.bg, drawn.bg)

    def _cell_at(self, x: int, y: int) -> tuple[vt.Run | None, str, int]:
        if (hint := self._hint()) and y == hint[0] and hint[1].start <= x < hint[1].end:
            run = hint[1]
            for column, text, width in run.others:
                if column == x:
                    return run, text, width
            return run, run.text[x - run.start :][:1], 1
        return super()._cell_at(x, y)

    def keyPressEvent(self, event) -> None:
        is_plain = not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if is_plain and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Right) and self._hint():
            suggestion, self._suggestion = self._suggestion, ""
            self._type(self.terminal.encode_paste(suggestion))
            return
        super().keyPressEvent(event)

    def focus_terminal(self) -> None:
        self.setFocus()

    def shutdown(self) -> None:
        if self.session:
            self.session.close()
        elif self._console:
            self._console.discard()
            self._console = None

    def _start(self) -> None:
        self._fit()
        try:
            self.session.start(self.terminal.cols, self.terminal.rows)
        except OSError as error:
            self._notice(tr("The shell could not be started: {error}").format(error=error))

    @Slot(int)
    def _on_exited(self, code: int) -> None:
        if code != 0:
            self._notice(tr("The process exited with code {code}").format(code=code))
        self.finished.emit(code)

    def _notice(self, message: str) -> None:
        self.feed(f"\r\n\x1b[91m[{message}]\x1b[0m\r\n")
