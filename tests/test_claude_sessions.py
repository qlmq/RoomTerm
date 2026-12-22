"""Resuming Claude Code after a restart, with a stand-in for it in real shells."""

import json
import sys
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import PySide6QtAds as ads
import pytest
from PySide6.QtWidgets import QMessageBox

from roomterm.profiles import ProfileSet
from roomterm.shells import installed_shells
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELLS = {profile.icon: profile for profile in installed_shells()}

# Like Claude Code, describes itself in sessions/<pid>.json; also logs its start.
STAND_IN = """
import json, os, pathlib, sys, time
folder = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
args = sys.argv[1:]
session = {"kind": "interactive", "cwd": os.getcwd(), "status": os.environ["STAND_IN_STATUS"],
           "sessionId": args[1] if args[:1] == ["--resume"] else os.environ["STAND_IN_ID"]}
(folder / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(session))
with (folder / "starts.jsonl").open("a") as log:
    log.write(json.dumps([args, os.getcwd()]) + "\\n")
time.sleep(60)
"""


@pytest.fixture
def claude(tmp_path, monkeypatch):
    """Put the stand-in on the PATH; returns the folder it uses."""
    folder, programs = tmp_path / "claude", tmp_path / "bin"
    (folder / "sessions").mkdir(parents=True)
    (folder / "projects" / "some-project").mkdir(parents=True)
    programs.mkdir()
    script = programs / "stand_in.py"
    script.write_text(STAND_IN)
    (programs / "claude.cmd").write_text(f'@"{sys.executable}" "{script}" %*\n')
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    monkeypatch.setenv("STAND_IN_ID", str(uuid4()))
    monkeypatch.setenv("STAND_IN_STATUS", "idle")
    monkeypatch.setenv("PATH", str(programs), prepend=";")
    return folder


def starts(folder):
    log = folder / "starts.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture
def open_window(tmp_path):
    windows = []

    def open_(shell, restore=False):
        manager = WindowManager(ProfileSet([shell], shell), tmp_path / "session.json")
        if restore:
            assert manager.restore()
        window = manager.windows[0] if restore else manager.create_window()
        windows.append(window)
        return window

    yield open_
    for window in windows:
        window.close()
    pause(300)


def with_claude(shell, folder):
    """The shell, able to find the stand-in."""
    if shell.icon != "git":
        return shell
    # An exported function: a script would not run as a child of the shell here,
    # unlike the real claude.exe. Not through os.environ, which changes the case.
    python, script = Path(sys.executable), folder.parent / "bin" / "stand_in.py"
    function = f'() {{ "{python.as_posix()}" "{script.as_posix()}" "$@"; }}'
    return replace(shell, env={"BASH_FUNC_claude%%": function})


def run_claude(window, project, folder):
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    window.show()
    cd = "cd /d" if terminal.profile.icon == "cmd" else "cd"
    terminal.session.write(f'{cd} "{project}"\rclaude\r')
    assert wait_until(lambda: starts(folder))
    pause(200)


def saved_command(window):
    return window.manager._states([window])[0].panes[0].command


def command_in(tmp_path):
    saved = json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))
    return saved["windows"][0]["panes"][0]["command"]


def project_with_conversation(tmp_path, folder, monkeypatch):
    session_id = str(uuid4())
    monkeypatch.setenv("STAND_IN_ID", session_id)
    (folder / "projects" / "some-project" / f"{session_id}.jsonl").touch()
    project = tmp_path / "my project"
    project.mkdir()
    return project, session_id


@pytest.mark.parametrize("shell", ["powershell", "pwsh", "cmd", "git"])
def test_restart_resumes_the_conversation(shell, tmp_path, claude, open_window, monkeypatch):
    if shell not in SHELLS:
        pytest.skip("not installed")
    project, session_id = project_with_conversation(tmp_path, claude, monkeypatch)
    profile = with_claude(SHELLS[shell], claude)
    window = open_window(profile)
    run_claude(window, project, claude)
    window.manager.quit(restart=True)
    assert window.manager.restart_requested
    pause(300)

    window = open_window(profile, restore=True)
    # Not running yet, but not forgotten if RoomTerm is closed right away.
    assert saved_command(window) == f"claude --resume {session_id}"
    assert wait_until(lambda: len(starts(claude)) == 2)
    assert starts(claude)[1] == [["--resume", session_id], str(project)]
    # The folder is only for that shell, not for new ones like it.
    assert window.terminals()[0].profile is profile


def test_closing_the_last_window_keeps_the_conversation(tmp_path, claude, open_window, monkeypatch):
    project, session_id = project_with_conversation(tmp_path, claude, monkeypatch)
    window = open_window(SHELLS["cmd"])
    run_claude(window, project, claude)
    window.close()
    assert command_in(tmp_path) == f"claude --resume {session_id}"


def test_session_without_messages_starts_anew(tmp_path, claude, open_window):
    window = open_window(SHELLS["cmd"])
    run_claude(window, tmp_path, claude)
    window.close()
    assert command_in(tmp_path) == "claude"


@pytest.mark.parametrize("restart", [False, True])
def test_asks_before_interrupting_claude(restart, tmp_path, claude, open_window, monkeypatch):
    monkeypatch.setenv("STAND_IN_STATUS", "busy")
    window = open_window(SHELLS["cmd"])
    run_claude(window, tmp_path, claude)
    questions, answers = [], [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]

    def question(_parent, _title, text, *_):
        questions.append(text)
        return answers.pop(0)

    monkeypatch.setattr(QMessageBox, "question", question)
    window.manager.quit(restart)
    assert window.isVisible() and not window.manager.restart_requested
    window.manager.quit(restart)
    assert not window.isVisible() and window.manager.restart_requested == restart
    assert "Command Prompt" in questions[0]


@pytest.mark.parametrize("content", ["", "[]", "{}", '{"kind": "interactive", "sessionId": "x & y", "cwd": "C:/"}'])
def test_unexpected_session_files_are_ignored(tmp_path, claude, open_window, content):
    window = open_window(SHELLS["cmd"])
    run_claude(window, tmp_path, claude)
    for path in (claude / "sessions").iterdir():
        path.write_text(content)
    window.close()
    assert command_in(tmp_path) is None
