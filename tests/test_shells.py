"""Shell detection, the shell buttons, which shell a pane gets, and its folder."""

import json

import pytest
from PySide6.QtCore import QModelIndex, Qt

from roomterm import paths, settings, shells, theme
from roomterm.profiles import ShellProfile, load_profiles
from roomterm.settings_dialog import SettingsDialog
from roomterm.shell_integration import reporting_folder
from common import BELOW, OTHER, RIGHT, SHELL, TAB, actions, focus, titles
from qt_wait import wait_until


def shell_buttons(window):
    """Their names, as the tooltips begin with them."""
    layout = window.title_bar._shells
    return [layout.itemAt(i).widget().toolTip().splitlines()[0] for i in range(layout.count())]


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
    # Their order does not change the default.
    settings.update({settings.SHELL_ORDER: ["Mine"]})
    profiles = load_profiles()
    assert [profile.name for profile in profiles.profiles] == ["Mine", *names]
    assert profiles.default.name == "PowerShell"
    assert profiles.find("Command Prompt").command[1] == "/k"
    for chosen, default in (("Mine", "Mine"), ("Removed", "PowerShell")):
        settings.update({settings.DEFAULT_SHELL: chosen})
        assert load_profiles().default.name == default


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
    menu["Hide from the toolbar"].trigger()
    assert shell_buttons(window) == ["Shell"]
    assert settings.get(settings.HIDDEN_SHELLS, []) == ["Other"]


def test_settings_page(window):
    settings.update({
        settings.HIDDEN_SHELLS: ["Other", "Uninstalled"], "future": 1,
        settings.SHELL_ORDER: ["Uninstalled", "Shell"],
    })  # fmt: skip
    window.manager.apply_settings()
    assert shell_buttons(window) == ["Shell"]

    dialog = SettingsDialog(window, window.manager.profiles)
    page = dialog.pages[2]
    first, second = page.toolbar.item(0), page.toolbar.item(1)
    assert first.checkState() == Qt.CheckState.Checked
    assert second.checkState() == Qt.CheckState.Unchecked
    second.setCheckState(Qt.CheckState.Checked)
    # What the list does when an item is dropped.
    page.toolbar.model().moveRow(QModelIndex(), 0, QModelIndex(), 2)
    page.default.setCurrentText("Other")
    assert page.new_tab.currentData() is False
    page.new_tab.setCurrentIndex(1)
    dialog.accept()
    window.manager.apply_settings()

    assert shell_buttons(window) == ["Other", "Shell"]
    assert settings.get(settings.SHELL_ORDER, []) == ["Other", "Shell", "Uninstalled"]
    assert settings.get(settings.HIDDEN_SHELLS, []) == ["Uninstalled"]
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
