"""The current folder of the shells is known, and restored; runs real shells."""

import PySide6QtAds as ads
import pytest

from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.shell_integration import reported_folder, reporting_folder
from roomterm.shells import installed_shells
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELLS = {profile.icon: profile for profile in installed_shells()}


@pytest.mark.parametrize("shell", ["powershell", "pwsh", "cmd", "git"])
def test_folder_is_restored(shell, tmp_path):
    if shell not in SHELLS:
        pytest.skip("not installed")
    profiles = ProfileSet([SHELLS[shell]], SHELLS[shell])
    folder = tmp_path / "日本 語"
    folder.mkdir()
    manager = WindowManager(profiles, tmp_path / "session.json")
    window = manager.create_window()
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    window.show()
    assert wait_until(lambda: terminal.cwd)
    terminal.session.write(f'{"cd /d" if shell == "cmd" else "cd"} "{folder}"\r')
    assert wait_until(lambda: terminal.cwd == str(folder))
    manager.quit()
    pause(300)

    manager = WindowManager(profiles, tmp_path / "session.json")
    assert manager.restore()
    terminal = manager.windows[0].terminals()[0]
    told = []
    terminal._host.folder_received.connect(told.append)
    assert wait_until(lambda: told)
    assert reported_folder(told[0]) == str(folder)
    manager.quit()
    pause(300)


def test_other_sequences_and_network_folders_are_ignored(tmp_path):
    shell = ShellProfile("Shell", ["cmd.exe"])
    manager = WindowManager(ProfileSet([shell], shell))
    window = manager.create_window()
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    window.show()
    assert wait_until(lambda: terminal.cwd)
    before, told = terminal.cwd, []
    terminal._host.folder_received.connect(told.append)
    for sequence in ("4;1;50", "9;\\\\server\\share", "9;", "9;\"C:\\Windows\""):
        terminal._host.output.emit(f"\x1b]9;{sequence}\x1b\\")
        if sequence.startswith("9;\\"):
            assert wait_until(lambda: told)
            assert terminal.cwd == before
    assert wait_until(lambda: terminal.cwd == "C:\\Windows")
    assert len(told) == 3
    manager.quit()
    pause(300)


def test_own_commands_and_prompts_are_kept():
    script = ShellProfile("Script", ["pwsh.exe", "-File", "x.ps1"])
    assert reporting_folder(script) is script
    other = ShellProfile("Other", ["python.exe"])
    assert reporting_folder(other) is other
    prompt = reporting_folder(ShellProfile("cmd", ["cmd.exe"], env={"PROMPT": "$G"}))
    assert prompt.env["PROMPT"].endswith("$G")
    bash = reporting_folder(ShellProfile("bash", ["bash.exe"], env={"PROMPT_COMMAND": "mine"}))
    assert bash.env["PROMPT_COMMAND"].startswith("mine\n")
