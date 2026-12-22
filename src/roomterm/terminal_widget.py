"""xterm.js in a web view, and the terminal pane that connects it to a PtySession."""

from __future__ import annotations

import sys
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

from roomterm.appearance import Appearance
from roomterm.conpty import ConPty
from roomterm.i18n import tr
from roomterm.profiles import ShellProfile
from roomterm.pty_session import PtySession
from roomterm.shell_integration import reported_folder, reporting_folder

# How long a program started by typing its command may take to show up.
COMMAND_GRACE_S = 30

TERMINAL_URL = QUrl.fromLocalFile(str(Path(__file__).with_name("web") / "terminal.html"))


class _Page(QWebEnginePage):
    def acceptNavigationRequest(self, url, _type, _is_main_frame) -> bool:
        # Dropped files and stray links must never replace the terminal.
        return url == TERMINAL_URL

    def javaScriptConsoleMessage(self, level, message, line, source) -> None:
        print(f"[terminal.js] {level.name} {source}:{line} {message}", file=sys.stderr)


class _Host(QObject):
    """The object terminal.js talks to over QWebChannel."""

    output = Signal(str)
    notice = Signal(str)
    focusRequested = Signal()
    startRequested = Signal(int, int)
    appearanceChanged = Signal(str)

    ready_received = Signal()
    start_received = Signal(int, int)
    input_received = Signal(str)
    resize_received = Signal(int, int)
    acknowledged = Signal()
    folder_received = Signal(str)

    def __init__(self, parent: QObject, appearance: str, is_preview: bool) -> None:
        super().__init__(parent)
        self._appearance = appearance
        self._is_preview = is_preview

    def set_appearance(self, appearance: str) -> None:
        self._appearance = appearance
        self.appearanceChanged.emit(appearance)

    @Property(str, notify=appearanceChanged)
    def appearance(self) -> str:
        return self._appearance

    @Property(bool, constant=True)
    def isPreview(self) -> bool:
        return self._is_preview

    @Property(int, constant=True)
    def windowsBuild(self) -> int:
        return sys.getwindowsversion().build

    @Slot()
    def ready(self) -> None:
        self.ready_received.emit()

    @Slot(int, int)
    def start(self, cols: int, rows: int) -> None:
        self.start_received.emit(cols, rows)

    @Slot(str)
    def input(self, text: str) -> None:
        self.input_received.emit(text)

    @Slot(int, int)
    def resize(self, cols: int, rows: int) -> None:
        self.resize_received.emit(cols, rows)

    @Slot()
    def acknowledge(self) -> None:
        self.acknowledged.emit()

    @Slot(str)
    def folder(self, path: str) -> None:
        self.folder_received.emit(path)

    @Slot(str)
    def copy(self, text: str) -> None:
        if text:
            QGuiApplication.clipboard().setText(text)

    @Slot(result=str)
    def clipboardText(self) -> str:
        return QGuiApplication.clipboard().text()


class TerminalView(QWebEngineView):
    """The terminal screen alone, without a shell."""

    def __init__(self, appearance: Appearance, is_preview: bool = False) -> None:
        super().__init__()
        self._host = _Host(self, appearance.to_json(), is_preview)

        page = _Page(self)
        # Shown until xterm.js has loaded, and around its rows.
        page.setBackgroundColor(QColor(appearance.background))
        page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.ShowScrollBars, False
        )
        channel = QWebChannel(page)
        channel.registerObject("host", self._host)
        page.setWebChannel(channel)
        self.setPage(page)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.load(TERMINAL_URL)

    def set_appearance(self, appearance: Appearance) -> None:
        self.page().setBackgroundColor(QColor(appearance.background))
        self._host.set_appearance(appearance.to_json())


class TerminalPreview(TerminalView):
    """Shows a fixed text in the appearance being chosen."""

    def __init__(self, appearance: Appearance, text: str) -> None:
        super().__init__(appearance, is_preview=True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._host.ready_received.connect(lambda: self._host.notice.emit(text))


class TerminalWidget(TerminalView):
    """A terminal pane. Loading the page and starting the console take a while, so one
    can be made in advance; `run` then starts the shell. Disposing of it, whether or not
    it was used, must call shutdown()."""

    finished = Signal(int)

    def __init__(self, appearance: Appearance) -> None:
        super().__init__(appearance)
        self.profile: ShellProfile | None = None
        self.session: PtySession | None = None
        self.cwd: str | None = None  # Unknown until the shell tells it, if it does.
        self._typed: str | None = None
        self._typed_at = 0.0
        self._ready = False
        self._key_filter: QObject | None = None
        self._console: ConPty | None = None
        try:
            self._console = ConPty(80, 24)  # Gets the size of the pane later.
        except OSError:
            pass  # The session tries again and reports the error.
        self._host.ready_received.connect(self._on_ready)
        self._host.start_received.connect(self._start)
        self._host.folder_received.connect(self._on_folder)

    def set_key_filter(self, key_filter: QObject) -> None:
        """Let `key_filter` see the keys pressed before the web view does."""
        self._key_filter = key_filter
        if self._ready:
            self.focusProxy().installEventFilter(key_filter)

    def run(
        self, profile: ShellProfile, cwd: str | None = None, command: str | None = None
    ) -> None:
        """Start the shell as soon as the page is loaded and has its size.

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
        self._host.input_received.connect(session.write)
        self._host.resize_received.connect(session.resize)
        self._host.acknowledged.connect(session.acknowledge)
        session.output.connect(self._host.output)
        session.exited.connect(self._on_exited)
        if self._ready:
            self._on_ready()

    def pending_command(self) -> str | None:
        """The `command` given to `run`, while that may still be starting."""
        is_recent = time.monotonic() - self._typed_at < COMMAND_GRACE_S
        return self._typed if is_recent else None

    @Slot(str)
    def _on_folder(self, path: str) -> None:
        self.cwd = reported_folder(path) or self.cwd

    @Slot()
    def _on_ready(self) -> None:
        self._ready = True
        if self._key_filter:
            self.focusProxy().installEventFilter(self._key_filter)
        if self.session:
            # Once the pane just added has been laid out.
            QTimer.singleShot(0, self, self._request_start)

    def _request_start(self) -> None:
        self._host.startRequested.emit(self.width(), self.height())

    def focus_terminal(self) -> None:
        self.setFocus()
        self._host.focusRequested.emit()

    def shutdown(self) -> None:
        if self.session:
            self.session.close()
        elif self._console:
            self._console.discard()
            self._console = None

    @Slot(int, int)
    def _start(self, cols: int, rows: int) -> None:
        try:
            self.session.start(cols, rows)
        except OSError as error:
            self._notice(tr("The shell could not be started: {error}").format(error=error))

    @Slot(int)
    def _on_exited(self, code: int) -> None:
        if code != 0:
            self._notice(tr("The process exited with code {code}").format(code=code))
        self.finished.emit(code)

    def _notice(self, message: str) -> None:
        self._host.notice.emit(f"\r\n\x1b[91m[{message}]\x1b[0m\r\n")
