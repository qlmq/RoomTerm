"""Runs real shells; needs Windows."""

import ctypes
import nt
import os
import re
import time

import pytest

from roomterm import conpty
from roomterm.claude_sessions import _parent_pids
from roomterm.conpty import ConPty
from roomterm.profiles import ShellProfile
from roomterm.pty_session import MAX_BUFFERED_CHARS, PtySession
from qt_wait import pause, wait_until

CMD = ShellProfile("cmd", ["cmd.exe"])
# Takes longer to start, and to notice that it should end.
POWERSHELL = ShellProfile("PowerShell", ["powershell.exe", "-NoLogo", "-NoProfile"])


def is_running(pid: int) -> bool:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return False
    running = kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
    kernel32.CloseHandle(handle)
    return running


def children() -> set[int]:
    return {pid for pid, parent in _parent_pids().items() if parent == os.getpid()}


class Shell:
    def __init__(self, profile=CMD, console=None) -> None:
        self.text = ""
        self.exit_codes: list[int] = []
        self.session = PtySession(profile, console=console)
        self.session.output.connect(self._on_output)
        self.session.exited.connect(self.exit_codes.append)
        self.session.start(101, 31)
        self.pid = self.session.pid

    def _on_output(self, text: str) -> None:
        self.text += text
        self.session.acknowledge()

    def wait_for(self, text: str) -> bool:
        return wait_until(lambda: text in self.text)


@pytest.fixture
def shell():
    shell = Shell()
    assert shell.wait_for(">")
    yield shell
    shell.session.close()


def test_output_input_and_exit_code(shell):
    shell.session.write("echo ^<日本語^>\r")  # Not what is echoed while typing.
    assert shell.wait_for("<日本語>")
    shell.session.write("for /L %i in (0,0,1) do @echo busy%OS%\r")
    assert shell.wait_for("busyWindows_NT\r\nbusyWindows_NT")
    shell.session.write("\x03")
    shell.session.write("echo alive%OS%\r")
    assert shell.wait_for("aliveWindows_NT")
    # The exit code arrives after all output.
    shell.session.write("(for /L %i in (1,1,5000) do @echo %i) & echo END%OS% & exit 7\r")
    assert wait_until(lambda: shell.exit_codes)
    assert shell.exit_codes == [7]
    assert "ENDWindows_NT" in shell.text


def test_close_is_prompt_when_shell_is_running():
    shell = Shell(POWERSHELL)
    assert shell.wait_for("PS ")
    started = time.monotonic()
    shell.session.close()
    assert wait_until(lambda: not is_running(shell.pid))
    assert time.monotonic() - started < 1.5  # Not via the forced-termination path.


def test_unacknowledged_output_is_bounded(shell):
    shell.session.output.disconnect()
    shell.session.write(f"for /L %i in (0,0,1) do @echo {'x' * 90}\r")
    assert wait_until(lambda: shell.session._buffered >= MAX_BUFFERED_CHARS)
    pause(300)
    assert shell.session._buffered < MAX_BUFFERED_CHARS + 100_000


def test_missing_shell_is_reported():
    with pytest.raises(FileNotFoundError):
        PtySession(ShellProfile("x", ["no-such-shell.exe"])).start(80, 24)


def test_shells_get_the_variables_from_before_the_start(monkeypatch):
    monkeypatch.setitem(nt.environ, "RtMixedCase", "kept")
    monkeypatch.setitem(nt.environ, "RtReplaced", "before")
    monkeypatch.setenv("RTMIXEDCASE", "changed by a library")
    monkeypatch.setenv("RTADDED", "by a library")
    shell = Shell(ShellProfile("cmd", ["cmd.exe"], env={"RTREPLACED": "own", "RtNew": "too"}))
    shell.session.write("set RT & exit\r")
    assert wait_until(lambda: shell.exit_codes)
    # On a busy computer, the console puts sequences for the cursor or title between them.
    text = re.sub(r"\x1b(\[[\d;?]*[a-zA-Z]|\].*?(\x07|\x1b\\))", "", shell.text)
    found = re.findall(r"^(rt\w+)=(.*?)\s*$", text, re.IGNORECASE | re.MULTILINE)
    assert found == [("RtMixedCase", "kept"), ("RtNew", "too"), ("RtReplaced", "own")]


def test_rapid_open_and_close_leaves_no_shell_and_does_not_hang():
    # A hang here would freeze the whole app; faulthandler_timeout reports it.
    pids = []
    for round_ in range(20):
        shells = [Shell(POWERSHELL), Shell(POWERSHELL)]
        pids += [shell.pid for shell in shells]
        pause([0, 2, 20, 50][round_ % 4])
        for shell in shells:
            shell.session.close()
    assert wait_until(lambda: not any(map(is_running, pids)), 10)


def test_start_after_close_launches_nothing():
    # A pane may be closed before its shell is started.
    session = PtySession(CMD)
    for _ in range(2):  # The second time changes nothing.
        session.close()
    session.start(80, 24)
    try:
        assert session.pid is None
    finally:
        if session._pty:
            session._pty.request_stop()


def test_console_made_in_advance_is_used():
    before = children()
    shell = Shell(console=ConPty(80, 24))
    shell.session.write("mode con\r")
    # The lines and the columns, each with its name in the language of Windows.
    assert wait_until(lambda: re.search(r"\b31\s\D+\b101\s", shell.text))
    assert len(children() - before) == 2  # The console and the shell.
    shell.session.close()
    assert wait_until(lambda: not children() - before)


def test_no_program_starts_with_the_busy_cursor(monkeypatch):
    flags = []

    def create_process(*args, original=conpty._kernel32.CreateProcessW):
        flags.append(args[8]._obj.dwFlags)
        return original(*args)

    monkeypatch.setattr(conpty._kernel32, "CreateProcessW", create_process)
    monkeypatch.setattr(conpty._kernel32, "CreatePseudoConsole", None)  # Would show it.
    shell = Shell()
    is_ready = shell.wait_for(">")
    shell.session.close()
    assert is_ready
    assert [bool(flag & 0x80) for flag in flags] == [True, True]  # STARTF_FORCEOFFFEEDBACK


def test_console_starts_even_if_the_driver_refuses(monkeypatch):
    # The way without the busy cursor is not documented, and may stop working some day.
    monkeypatch.setattr(conpty._ntdll, "NtOpenFile", lambda *_: -0x3FFFFFDE)
    before = children()
    shell = Shell()
    shell.session.write("mode con\r")
    has_size = wait_until(lambda: re.search(r"\b31\s\D+\b101\s", shell.text))
    shell.session.close()
    assert has_size
    assert wait_until(lambda: not children() - before)


@pytest.mark.parametrize("delay_ms", [0, 500])
def test_unused_console_is_disposed_of(delay_ms):
    before = children()
    session = PtySession(CMD, console=ConPty(80, 24))
    pause(delay_ms)
    started = time.monotonic()
    session.close()
    assert time.monotonic() - started < 0.2
    assert wait_until(lambda: not children() - before)
