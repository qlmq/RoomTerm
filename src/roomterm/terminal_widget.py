"""The terminal pane, which connects a TerminalView to a PtySession, and the preview in
the settings."""

from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal, Slot

from roomterm.appearance import Appearance
from roomterm.conpty import ConPty
from roomterm.i18n import tr
from roomterm.profiles import ShellProfile
from roomterm.pty_session import PtySession
from roomterm.shell_integration import reported_folder, reporting_folder
from roomterm.terminal_view import TerminalView

# How long a program started by typing its command may take to show up.
COMMAND_GRACE_S = 30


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
        # Of Claude Code running in it, as last seen, if it does. The pane's icon shows it.
        self.claude_status: str | None = None
        self._typed: str | None = None
        self._typed_at = 0.0
        self._console: ConPty | None = None
        try:
            self._console = ConPty(80, 24)  # Gets the size of the pane later.
        except OSError:
            pass  # The session tries again and reports the error.
        self.folder_told.connect(self._on_folder)

    def run(
        self, profile: ShellProfile, cwd: str | None = None, command: str | None = None
    ) -> None:
        """Start the shell as soon as the pane has its size.

        `cwd` replaces the profile's folder; `command` is typed into the shell.
        """
        self.profile = profile
        self.cwd = cwd
        started = reporting_folder(replace(profile, cwd=cwd) if cwd else profile)
        self.session = session = PtySession(started, self, self._console)
        if command:
            session.write(command + "\r")
            self._typed, self._typed_at = command, time.monotonic()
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
        self.claude_status = status

    @Slot(str)
    def _on_folder(self, path: str) -> None:
        self.cwd = reported_folder(path) or self.cwd

    @Slot(str)
    def _on_output(self, text: str) -> None:
        self.feed(text)
        self.session.acknowledge()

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
