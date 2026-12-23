"""Shell detection, the toolbar's shell buttons, and the settings behind them."""

import json

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtTest import QTest

from roomterm import paths, settings, shells, theme
from roomterm.profiles import ProfileSet, ShellProfile, load_profiles
from roomterm.settings_dialog import SettingsDialog
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

ONE = ShellProfile("One", ["cmd.exe"], icon="cmd")
TWO = ShellProfile("Two", ["cmd.exe"])
PROFILES = ProfileSet([ONE, TWO], ONE)


@pytest.fixture
def window():
    window = WindowManager(PROFILES).create_window()
    window.show()
    pause(200)
    yield window
    window.close()
    pause(200)


def shell_buttons(window):
    layout = window.title_bar._shells
    return [layout.itemAt(i).widget() for i in range(layout.count())]


def titles(window):
    return [d.windowTitle() for d in window.dock_manager.dockWidgetsMap().values()]


def focus(window, dock):
    window._activate_pane(dock)
    assert wait_until(lambda: window.focused_pane() is dock)


def write_profiles(data):
    paths.USER_PROFILES_FILE.parent.mkdir(exist_ok=True)
    paths.USER_PROFILES_FILE.write_text(json.dumps(data), encoding="utf-8")


def test_detection_finds_windows_shells(monkeypatch):
    monkeypatch.setattr(shells, "_wsl_distributions", lambda: ["Ubuntu"])
    monkeypatch.setattr(shells, "_git_folder", lambda: None)
    found = {p.name: p for p in shells.installed_shells()}
    assert {"PowerShell", "Command Prompt"} <= set(found)
    assert "Git Bash" not in found
    if "Ubuntu" in found:  # Needs wsl.exe itself.
        assert found["Ubuntu"].command[1:] == ["-d", "Ubuntu", "--cd", "~"]


def test_own_profiles_are_added_and_replace_found_ones():
    assert load_profiles().default.name == "PowerShell"
    write_profiles({"profiles": [
        {"name": "Mine", "command": ["cmd.exe"]},
        {"name": "Command Prompt", "command": ["cmd.exe", "/k", "ver"]},
    ]})  # fmt: skip
    profiles = load_profiles()
    assert profiles.default.name == "PowerShell"
    assert profiles.profiles[-1].name == "Mine"
    assert profiles.find("Command Prompt").command[1] == "/k"
    settings.update({settings.DEFAULT_SHELL: "Mine"})
    assert load_profiles().default.name == "Mine"
    settings.update({settings.DEFAULT_SHELL: "Removed"})
    assert load_profiles().default.name == "PowerShell"


def test_every_profile_has_an_icon():
    for name in ("powershell", "pwsh", "cmd", "wsl", "git", "", "unknown"):
        assert not theme.shell_icon(ShellProfile("X", ["x"], icon=name)).isNull()


def test_buttons_open_their_shell(window):
    first, second = shell_buttons(window)
    QTest.mouseClick(second, Qt.MouseButton.LeftButton)
    (terminal,) = window.terminals()
    assert terminal.profile is TWO
    focus(window, window.dock_manager.findDockWidget("pane-1"))
    QTest.mouseClick(first, Qt.MouseButton.LeftButton)
    one, two = (window.dock_manager.findDockWidget(f"pane-{n}") for n in (2, 1))
    assert one.widget().profile is ONE
    assert one.dockAreaWidget() is two.dockAreaWidget()  # A tab.


def test_new_panes_use_the_focused_shell(window):
    assert window.add_pane(ads.CenterDockWidgetArea).widget().profile is ONE
    dock = window.add_pane(ads.RightDockWidgetArea, TWO)
    focus(window, dock)
    split = window.add_pane(ads.BottomDockWidgetArea)
    assert split.widget().profile is TWO
    assert split.dockAreaWidget() is not dock.dockAreaWidget()


def test_titles_number_only_repeated_shells(window):
    for _ in range(3):
        window.add_pane(ads.CenterDockWidgetArea, ONE)
    window.add_pane(ads.CenterDockWidgetArea, TWO)
    assert titles(window) == ["One", "One (2)", "One (3)", "Two"]


def test_context_menu(window):
    menu = window._create_shell_menu(TWO)
    actions = {a.text(): a for a in menu.actions()}
    actions["Split down"].trigger()
    assert window.terminals()[0].profile is TWO
    actions["Hide from the toolbar"].trigger()
    assert len(shell_buttons(window)) == 1
    assert settings.get(settings.HIDDEN_SHELLS, []) == ["Two"]


def test_settings_dialog_changes_toolbar_and_default(window):
    settings.update({settings.HIDDEN_SHELLS: ["Two", "Uninstalled"], "future": 1})
    window.manager.apply_settings()
    assert len(shell_buttons(window)) == 1

    dialog = SettingsDialog(window, window.manager.profiles)
    page = dialog.pages[3]
    one, two = page.toolbar.item(0), page.toolbar.item(1)
    assert one.checkState() == Qt.CheckState.Checked
    assert two.checkState() == Qt.CheckState.Unchecked
    one.setCheckState(Qt.CheckState.Unchecked)
    two.setCheckState(Qt.CheckState.Checked)
    page.default.setCurrentText("Two")
    dialog.accept()
    window.manager.apply_settings()

    assert len(shell_buttons(window)) == 1
    assert settings.get(settings.HIDDEN_SHELLS, []) == ["Uninstalled", "One"]
    assert settings.get("future", 0) == 1  # Other settings are kept.
    assert window.add_pane(ads.CenterDockWidgetArea).widget().profile is TWO


def test_order_of_shells_is_saved_and_shown(window):
    settings.update({settings.SHELL_ORDER: ["Uninstalled", "One"]})
    dialog = SettingsDialog(window, window.manager.profiles)
    page = dialog.pages[3]
    page.toolbar.item(0).setCheckState(Qt.CheckState.Unchecked)
    # What the list does when an item is dropped.
    page.toolbar.model().moveRow(QModelIndex(), 0, QModelIndex(), 2)
    dialog.accept()
    assert settings.get(settings.SHELL_ORDER, []) == ["Two", "One", "Uninstalled"]
    assert settings.get(settings.HIDDEN_SHELLS, []) == ["One"]
    settings.update({settings.HIDDEN_SHELLS: []})
    window.manager.apply_settings()
    assert window.manager.profiles.default is ONE
    tooltips = [button.toolTip() for button in shell_buttons(window)]
    assert [text.splitlines()[0] for text in tooltips] == ["Two", "One"]


def test_order_applies_at_start_without_changing_the_default():
    names = [profile.name for profile in load_profiles().profiles]
    settings.update({settings.SHELL_ORDER: [names[-1]]})
    profiles = load_profiles()
    assert [p.name for p in profiles.profiles] == [names[-1], *names[:-1]]
    assert profiles.default.name == names[0]
