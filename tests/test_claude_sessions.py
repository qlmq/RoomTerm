"""Resuming Claude Code after a restart, with a stand-in for it in real shells."""

import json
import sys
import uuid
from dataclasses import replace
from pathlib import Path

import pytest

from roomterm import claude_sessions, theme
from roomterm.profiles import ProfileSet
from roomterm.shell_integration import reported_folder
from roomterm.shells import installed_shells
from common import TAB, shells_run
from qt_wait import wait_until

SHELLS = [profile for profile in installed_shells() if profile.icon != "wsl"]

# Like Claude Code, describes itself in sessions/<pid>.json; also notes its start.
STAND_IN = """
import json, os, pathlib, sys, time, uuid
folder, cwd, args = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"]), os.getcwd(), sys.argv[1:]
session = {"kind": "interactive", "cwd": cwd, "status": "idle",
           "sessionId": args[1] if args[:1] == ["--resume"] else str(uuid.uuid5(uuid.NAMESPACE_URL, cwd))}
for place, data in ("sessions", session), ("starts", [cwd, args]):
    new = folder / f"{os.getpid()}.new"
    new.write_text(json.dumps(data))
    new.replace(folder / place / f"{os.getpid()}.json")
time.sleep(60)
"""


@pytest.fixture
def claude(tmp_path, monkeypatch):
    """Put the stand-in on the PATH; returns the folder it uses."""
    folder, programs = tmp_path / "claude", tmp_path / "bin"
    for name in ("sessions", "starts", "projects/some-project"):
        (folder / name).mkdir(parents=True)
    programs.mkdir()
    script = programs / "stand_in.py"
    script.write_text(STAND_IN)
    (programs / "claude.cmd").write_text(f'@"{sys.executable}" "{script}" %*\n')
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PATH", str(programs), prepend=";")
    return folder


def starts(folder):
    """The arguments of every start, by the folder."""
    found = {}
    for path in sorted((folder / "starts").iterdir(), key=lambda path: path.stat().st_mtime_ns):
        try:
            cwd, args = json.loads(path.read_text())
        except PermissionError:  # Just being written.
            continue
        found.setdefault(cwd, []).append(args)
    return found


def with_claude(shell, folder):
    """The shell, able to find the stand-in."""
    if shell.icon != "git":
        return shell
    # An exported function: a script would not run as a child of the shell here,
    # unlike the real claude.exe. Not through os.environ, which changes the case.
    python, script = Path(sys.executable), folder.parent / "bin" / "stand_in.py"
    function = f'() {{ "{python.as_posix()}" "{script.as_posix()}" "$@"; }}'
    return replace(shell, env={"BASH_FUNC_claude%%": function})


def run_claude(terminal, project, folder):
    """Start it in the project, which has a conversation. Returns the command for that."""
    project.mkdir()
    session = uuid.uuid5(uuid.NAMESPACE_URL, str(project))
    (folder / "projects" / "some-project" / f"{session}.jsonl").touch()
    cd = "cd /d" if "cmd.exe" in terminal.profile.command[0] else "cd"
    terminal.session.write(f'{cd} "{project}"\rclaude\r')
    return f"claude --resume {session}"


def test_restart_resumes_the_conversations_in_their_folders(start, tmp_path, claude):
    shells = [with_claude(shell, claude) for shell in SHELLS]
    assert {"powershell", "cmd"} <= {shell.icon for shell in shells}
    profiles = ProfileSet(shells, shells[0])
    projects = [tmp_path / f"日本 語 {shell.icon}" for shell in shells]
    manager = start(profiles)
    window = manager.create_window()
    window.show()
    terminals = [window.add_pane(TAB, shell).widget() for shell in shells]
    assert wait_until(lambda: shells_run(window))
    commands = [run_claude(*pair, claude) for pair in zip(terminals, projects)]
    assert wait_until(lambda: len(starts(claude)) == len(shells))
    assert [terminal.cwd for terminal in terminals] == [str(project) for project in projects]
    manager.quit(restart=True)
    assert manager.restart_requested

    (window,) = start(profiles, restore=True).windows
    terminals, told = window.terminals(), {}
    for shell, terminal in zip(shells, terminals):
        terminal.folder_told.connect(lambda text, name=shell.name: told.setdefault(name, text))
        # The folder is only for that shell, not for new ones like it.
        assert terminal.profile is shell
    # Not running yet, but not forgotten if RoomTerm is closed right away.
    assert [pane.command for pane in window.state({}).panes] == commands
    resumed = [[[], command.split()[1:]] for command in commands]
    assert wait_until(lambda: list(map(starts(claude).get, map(str, projects))) == resumed)
    assert [reported_folder(told[shell.name]) for shell in shells] == [str(p) for p in projects]


def test_what_is_read_of_a_session(start, tmp_path, claude):
    manager = start()
    window = manager.create_window()
    window.show()
    dock = window.add_pane(TAB)
    command = run_claude(dock.widget(), tmp_path / "project", claude)
    assert wait_until(lambda: starts(claude))

    def saved_command():
        return manager.states()[0].panes[0].command

    (description,), (conversation,) = (
        list((claude / name).rglob("*.json*")) for name in ("sessions", "projects")
    )
    content = json.loads(description.read_text())
    assert saved_command() == command and manager.panes_with_busy_claude() == []
    description.write_text(json.dumps({**content, "status": "busy"}))
    assert saved_command() == command and manager.panes_with_busy_claude() == [(window, dock)]
    conversation.unlink()  # Without a message yet, there is nothing to resume.
    assert saved_command() == "claude"
    unexpected = {"kind": "interactive", "sessionId": "x & y", "cwd": "C:/"}
    for text in ("", "[]", "{}", json.dumps(unexpected)):
        description.write_text(text)
        assert saved_command() is None

    conversation.touch()
    description.write_text(json.dumps(content))
    window.close()
    saved = json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))
    assert saved["windows"][0]["panes"][0]["command"] == command


def test_tabs_show_what_claude_is_doing(window, tmp_path, claude):
    manager = window.manager
    manager._claude_timer.setInterval(50)
    manager._working_timer.setInterval(20)
    docks = [window.add_pane(TAB) for _ in range(2)]
    assert wait_until(lambda: shells_run(window))

    def marked(window, name="claude"):
        own = theme.icon(name).cacheKey()
        return [dock.windowTitle() for dock in window._docks() if dock.icon().cacheKey() == own]

    def picture(dock):
        return dock.icon().pixmap(16).toImage()

    run_claude(docks[1].widget(), tmp_path / "project", claude)
    assert wait_until(lambda: marked(window) == ["Shell (2)"])
    # The mark turns while it is working.
    file, = (claude / "sessions").glob("*.json")
    idle = json.loads(file.read_text())
    file.write_text(json.dumps(idle | {"status": "busy"}))
    turning, seen = {theme.working_icon(n).cacheKey() for n in range(theme.WORKING_STEPS)}, set()
    assert wait_until(lambda: seen.add(docks[1].icon().cacheKey()) or seen >= turning)
    for status in ("waiting", "shell"):  # For the user, or for a command in the background.
        file.write_text(json.dumps(idle | {"status": status}))
        assert wait_until(lambda: marked(window, f"claude-{status}") == ["Shell (2)"])
        assert not manager._working_timer.isActive()
    file.write_text(json.dumps(idle | {"status": "something new"}))
    assert wait_until(lambda: marked(window) == ["Shell (2)"])

    # Also right after moving to another window.
    window.move_pane(docks[1])
    other = manager.windows[-1]
    assert other is not window and marked(other) == ["Shell"] and marked(window) == []
    other.terminals()[0].session.write("\x03")
    assert wait_until(lambda: marked(other) == [])
    assert picture(docks[0]) == picture(other._docks()[0])  # That of the shell again.
    other.close()
    window.close()
    assert not manager._claude_timer.isActive() and not manager._working_timer.isActive()


def test_processes_are_listed_only_if_needed_and_once(claude, monkeypatch):
    listed = []
    parents = {30: 20, 31: 20, 32: 31, 20: 10, 33: 99}
    monkeypatch.setattr(claude_sessions, "_parent_pids", lambda: listed.append(True) or parents)
    status = claude_sessions.shells_with_claude
    assert status({20}) == {} and listed == []

    def tell(pid, **data):
        data = {"kind": "interactive", "status": f"of {pid}"} | data
        (claude / "sessions" / f"{pid}.json").write_text(json.dumps(data))

    for pid in (30, 32, 33):
        tell(pid)
    tell(31, kind="bg")
    assert status(set()) == {} and listed == []
    assert status({20, 5}) == {20: "of 30"} and listed == [True]  # Not that of one it started.
    assert status({10, 31}) == {10: "of 30", 31: "of 32"}
    (claude / "sessions" / "30.json").write_text("[]")
    assert status({20}) == {20: "of 32"}
