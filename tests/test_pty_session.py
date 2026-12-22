"""Runs real shells; needs Windows."""

import ctypes
import os
import subprocess
import time

import pytest
from roomterm.conpty import ConPty
from roomterm.profiles import ShellProfile
from roomterm.pty_session import PtySession
from qt_wait import pause, wait_until

SHELL = ["powershell.exe", "-NoLogo", "-NoProfile"]


def is_running(pid: int) -> bool:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return False
    running = kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
    kernel32.CloseHandle(handle)
    return running


class Shell:
    def __init__(self, **profile) -> None:
        self.text = ""
        self.exit_codes: list[int] = []
        self.session = PtySession(ShellProfile("test", SHELL, **profile))
        self.session.output.connect(self._on_output)
        self.session.exited.connect(self.exit_codes.append)
        self.session.start(100, 30)
        self.pid = self.session.pid

    def _on_output(self, text: str) -> None:
        self.text += text
        self.session.acknowledge()

    def wait_for(self, text: str) -> bool:
        return wait_until(lambda: text in self.text)


@pytest.fixture
def shell():
    shell = Shell()
    assert shell.wait_for("PS ")
    yield shell
    shell.session.close()


def test_japanese_round_trip(shell):
    shell.session.write("'<' + '日本語' + '>'\r")
    assert shell.wait_for("<日本語>")


def test_exit_code_arrives_after_all_output(shell):
    shell.session.write("1..5000; 'EN' + 'D'; exit 7\r")
    assert wait_until(lambda: shell.exit_codes)
    assert shell.exit_codes == [7]
    assert "END" in shell.text


def test_ctrl_c_interrupts(shell):
    shell.session.write("while (1) { 'x' * 50 }\r")
    assert shell.wait_for("x" * 50)
    shell.session.write("\x03")
    pause(500)
    shell.session.write("'AL' + 'IVE'\r")
    assert shell.wait_for("ALIVE")


def test_close_is_prompt_when_shell_is_running(shell):
    started = time.monotonic()
    shell.session.close()
    assert wait_until(lambda: not is_running(shell.pid))
    assert time.monotonic() - started < 1.5  # Not via the forced-termination path.


@pytest.mark.parametrize("delay_ms", [0, 50])
def test_close_during_startup_leaves_no_shell(delay_ms):
    shell = Shell()
    pause(delay_ms)
    shell.session.close()
    assert wait_until(lambda: not is_running(shell.pid), 5)


def test_unacknowledged_output_is_bounded(shell):
    shell.session.output.disconnect()
    shell.session.write("while (1) { 'x' * 200 }\r")
    pause(3000)
    assert shell.session._buffered < 1_100_000


def test_missing_shell_is_reported():
    with pytest.raises(FileNotFoundError):
        PtySession(ShellProfile("x", ["no-such-shell.exe"])).start(80, 24)


def test_rapid_open_and_close_does_not_hang():
    # A hang here would freeze the whole app; faulthandler_timeout reports it.
    pids = []
    for round_ in range(20):
        shells = [Shell(), Shell()]
        pids += [shell.pid for shell in shells]
        pause([0, 0, 2, 20][round_ % 4])
        for shell in shells:
            shell.session.close()
    assert wait_until(lambda: not any(map(is_running, pids)), 10)


def test_start_after_close_launches_nothing():
    # A pane closed while its page is loading still reports ready afterwards.
    session = PtySession(ShellProfile("test", SHELL))
    session.close()
    session.start(80, 24)
    try:
        assert session.pid is None
    finally:
        if session._pty:
            session._pty.request_stop()


def child_consoles() -> int:
    script = (
        "(Get-CimInstance Win32_Process -Filter "
        f"\"ParentProcessId={os.getpid()} AND Name='conhost.exe'\" | Measure-Object).Count"
    )
    command = ["powershell.exe", "-NoProfile", "-Command", script]
    result = subprocess.run(
        command, capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
    )
    return int(result.stdout)


def test_console_made_in_advance_is_used():
    before = child_consoles()
    session = PtySession(ShellProfile("test", SHELL), console=ConPty(80, 24))
    text = []
    session.output.connect(lambda batch: (text.append(batch), session.acknowledge()))
    session.start(101, 31)
    session.write("\"<$([Console]::WindowWidth)x$([Console]::WindowHeight)>\"\r")
    assert wait_until(lambda: "<101x31>" in "".join(text))
    assert child_consoles() == before + 1
    session.close()
    assert wait_until(lambda: child_consoles() == before)


@pytest.mark.parametrize("delay_ms", [0, 500])
def test_unused_console_is_disposed_of(delay_ms):
    before = child_consoles()
    session = PtySession(ShellProfile("test", SHELL), console=ConPty(80, 24))
    pause(delay_ms)
    started = time.monotonic()
    session.close()
    assert time.monotonic() - started < 0.2
    assert wait_until(lambda: child_consoles() == before)
