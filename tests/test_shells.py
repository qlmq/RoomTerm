"""Shell detection, the shell buttons, which shell a pane gets, and its folder."""

import json
from pathlib import Path

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog, QPushButton

from roomterm import paths, settings, shells, theme
from roomterm.profiles import ShellProfile, load_profiles
from roomterm.settings_dialog import SettingsDialog
from roomterm.shell_integration import reporting_folder
from common import BELOW, OTHER, RIGHT, SHELL, TAB, actions, focus, titles
from qt_wait import wait_until


def test_detection_finds_windows_shells(monkeypatch):
    monkeypatch.setattr(shells, "_wsl_distributions", lambda: ["Ubuntu"])
    monkeypatch.setattr(shells, "_git_folder", lambda: None)
    found = {p.name: p for p in shells.installed_shells()}
    assert {"PowerShell", "Command Prompt"} <= set(found)
    assert "Git Bash" not in found
    if "Ubuntu" in found:  # Needs wsl.exe itself.
        assert found["Ubuntu"].command[1:] == ["-d", "Ubuntu", "--cd", "~"]


def test_own_profiles_are_added_and_replace_found_ones():
    names = [profile.name for profile in load_profiles().profiles]
    assert load_profiles().default.name == names[0] == "PowerShell"
    paths.USER_PROFILES_FILE.parent.mkdir(exist_ok=True)
    paths.USER_PROFILES_FILE.write_text(json.dumps({"profiles": [
        {"name": "Mine", "command": ["cmd.exe"]},
        {"name": "Command Prompt", "command": ["cmd.exe", "/k", "ver"]},
    ]}))  # fmt: skip
    profiles = load_profiles()
    assert [profile.name for profile in profiles.profiles] == [*names, "Mine"]
    assert profiles.default.name == "PowerShell"
    assert profiles.find("Command Prompt").command[1] == "/k"
    for chosen, default in (("Mine", "Mine"), ("Removed", "PowerShell")):
        settings.update({settings.DEFAULT_SHELL: chosen})
        assert load_profiles().default.name == default


@pytest.mark.parametrize("command", ["cmd.exe /k ver", []])
def test_own_profile_without_a_usable_command(command):
    paths.USER_PROFILES_FILE.parent.mkdir(exist_ok=True)
    profile = {"name": "Mine", "command": command}
    paths.USER_PROFILES_FILE.write_text(json.dumps({"profiles": [profile]}))
    with pytest.raises(ValueError, match="Mine"):  # Reported at the start.
        load_profiles()


def test_folder_to_start_in(tmp_path, monkeypatch):
    monkeypatch.setenv("WORK", str(tmp_path))
    (tmp_path / "chosen").mkdir()
    home, work, chosen = str(Path.home()), str(tmp_path), str(tmp_path / "chosen")
    for initial, default in (
        ("", home), ("~", home), (chosen, chosen), (r"%WORK%\chosen", chosen),
        ("gone", home), (work + "gone", home),
        ("C:", home),  # That is the current folder of the drive.
    ):  # fmt: skip
        settings.update({settings.INITIAL_FOLDER: initial})
        for cwd, folder in (
            ("~", home), ("%WORK%", work), (work, work), ("", default), (None, default),
            ("gone", default),
        ):  # fmt: skip
            assert ShellProfile("X", ["x"], cwd).working_directory == folder, (initial, cwd)


def test_new_panes_start_in_the_initial_folder(window, tmp_path):
    def folders(window):
        terminals = window.terminals()
        assert wait_until(lambda: all(terminal.cwd for terminal in terminals))
        return [terminal.cwd for terminal in terminals]

    home, chosen, other = str(Path.home()), str(tmp_path / "chosen"), str(tmp_path / "other")
    for folder in chosen, other:
        Path(folder).mkdir()
    window.add_pane(TAB)
    assert folders(window) == [home]
    settings.update({settings.INITIAL_FOLDER: chosen})  # From the next pane on.
    window.add_pane(TAB)
    window.add_pane(RIGHT)
    window.add_pane(TAB, ShellProfile("Own", ["cmd.exe"], cwd=other))
    window.add_pane(TAB, folder=other)
    assert folders(window) == [home, chosen, chosen, other, other]
    window.manager.open_window()
    assert folders(window.manager.windows[-1]) == [chosen]


def test_choosing_the_initial_folder(window, tmp_path, monkeypatch):
    messages, starts, answers = [], [], ["C:/Windows", ""]
    monkeypatch.setattr("roomterm.settings_dialog.report", lambda *args: messages.append(args))
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory",
        lambda _parent, _title, start: starts.append(start) or answers.pop(0),
    )  # fmt: skip

    def choose(text=None, browse=0):
        """What was in the field before, and whether the settings could be saved."""
        dialog = SettingsDialog(window, window.manager.profiles)
        page = dialog.pages[0]
        field, before = page.initial_folder, page.initial_folder.text()
        if text is not None:
            field.selectAll()
            QTest.keyClicks(field, text)
        for _ in range(browse):
            next(b for b in page.findChildren(QPushButton) if b.text() == "Browse...").click()
        dialog.accept()
        return before, dialog.result() == QDialog.DialogCode.Accepted

    chosen = tmp_path / "chosen"
    chosen.mkdir()
    assert choose() == ("", True)
    assert choose(f'"{chosen}"') == ("", True)  # As Explorer copies it.
    assert choose(f"{chosen}x") == (str(chosen), False)
    assert "not found" in str(messages[0][-1]) and len(messages) == 1
    assert choose(browse=2) == (str(chosen), True)  # Canceled the second time.
    assert starts == [str(chosen), r"C:\Windows"]
    assert choose(str(chosen)) == (r"C:\Windows", True)
    chosen.rmdir()  # Does not keep the user from changing other settings.
    assert choose() == (str(chosen), True)
    assert choose("%SystemRoot%") == (str(chosen), True)
    assert settings.get(settings.INITIAL_FOLDER, "") == "%SystemRoot%" and len(messages) == 1


def test_every_profile_has_an_icon():
    for name in ("powershell", "pwsh", "cmd", "wsl", "git", "", "unknown"):
        assert not theme.shell_icon(ShellProfile("X", ["x"], icon=name)).isNull()


def test_titles_number_only_repeated_shells(window):
    for profile in (SHELL, SHELL, SHELL, OTHER):
        window.add_pane(TAB, profile)
    assert titles(window) == ["Shell", "Shell (2)", "Shell (3)", "Other"]


@pytest.mark.parametrize("uses_default", [False, True])
def test_shell_of_new_panes(window, uses_default):
    settings.update({settings.NEW_TAB_USES_DEFAULT: uses_default})
    assert window.add_pane(TAB).widget().profile is SHELL
    dock = window.add_pane(RIGHT, OTHER)
    focus(window, dock)
    window._commands["new_tab"].trigger()
    tab = window.terminals()[-1]
    assert tab.profile is (SHELL if uses_default else OTHER)
    focus(window, dock)
    split = window.add_pane(BELOW)  # Always the one of the current pane.
    assert split.widget().profile is OTHER
    assert split.dockAreaWidget() is not dock.dockAreaWidget()


def test_menu_of_a_button(window):
    menu = actions(window._create_shell_menu(OTHER))
    menu["Split down"].trigger()
    assert [terminal.profile for terminal in window.terminals()] == [OTHER]
    menu["Open in new window"].trigger()
    new = window.manager.windows[-1]
    assert new is not window and [terminal.profile for terminal in new.terminals()] == [OTHER]


def test_choosing_the_default_shell(window):
    settings.update({"future": 1})
    dialog = SettingsDialog(window, window.manager.profiles)
    page = dialog.pages[0]
    assert page.default_shell.currentText() == "Shell" and page.new_tab.currentData() is False
    page.default_shell.setCurrentText("Other")
    page.new_tab.setCurrentIndex(1)
    dialog.accept()
    window.manager.apply_settings()
    assert settings.get(settings.NEW_TAB_USES_DEFAULT, False) is True
    assert settings.get("future", 0) == 1  # Other settings are kept.
    assert window.add_pane(TAB).widget().profile is OTHER


def test_only_local_folders_are_taken_from_the_output(window):
    terminal = window.add_pane(TAB).widget()
    assert wait_until(lambda: terminal.cwd)
    before, told = terminal.cwd, []
    terminal.folder_told.connect(told.append)
    for sequence in ("4;1;50", "9;\\\\server\\share", "9;", "9;\"C:\\Windows\""):
        terminal.feed(f"\x1b]9;{sequence}\x1b\\")
        if sequence.startswith("9;\\"):
            assert wait_until(lambda: told)
            assert terminal.cwd == before
    assert wait_until(lambda: terminal.cwd == "C:\\Windows")
    assert len(told) == 3


def test_own_commands_and_prompts_are_kept():
    script = ShellProfile("Script", ["pwsh.exe", "-File", "x.ps1"])
    assert reporting_folder(script) is script
    other = ShellProfile("Other", ["python.exe"])
    assert reporting_folder(other) is other
    prompt = reporting_folder(ShellProfile("cmd", ["cmd.exe"], env={"PROMPT": "$G"}))
    assert prompt.env["PROMPT"].endswith("$G")
    bash = reporting_folder(ShellProfile("bash", ["bash.exe"], env={"PROMPT_COMMAND": "mine"}))
    assert bash.env["PROMPT_COMMAND"].startswith("mine\n")


def test_shells_of_a_roomterm_started_from_one_of_its_shells(monkeypatch):
    for command, name in (["cmd.exe"], "PROMPT"), (["bash.exe"], "PROMPT_COMMAND"):
        for own in "", "mine":
            shell = ShellProfile("Shell", command)
            monkeypatch.setenv(name, own)
            outer = reporting_folder(shell).env[name]
            monkeypatch.setenv(name, outer)
            assert reporting_folder(shell).env[name] == outer
