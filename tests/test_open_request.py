"""Opening a folder that the command or the menu of Explorer gives."""

import ctypes
import os
import subprocess
import sys
import winreg
from ctypes import wintypes
from pathlib import Path

import pytest

from roomterm import explorer_menu, open_request, settings
from roomterm.open_request import PLACES, OpenRequest, parse
from roomterm.settings_dialog import GeneralPage, SettingsDialog
from roomterm.single_instance import SingleInstance
from common import TAB, docks, group, pane, shells_run
from qt_wait import pause, wait_until


NAME = "日本 語 & %TEMP%"  # Not to be taken for the variable.


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / NAME
    path.mkdir()
    return str(path)


def test_arguments(folder, monkeypatch, capsys):
    assert parse([]) is None
    assert parse([folder]) == OpenRequest(folder)
    assert parse(["--tab", folder]) == OpenRequest(folder, "tab")
    assert parse([folder, "--float"]) == OpenRequest(folder, "float")
    monkeypatch.chdir(folder)
    assert parse(["."]) == OpenRequest(folder)
    assert parse(["--right"]) == OpenRequest(folder, "right")
    assert parse([".."]) == OpenRequest(os.path.dirname(folder))
    open("-file", "w").close()
    assert parse(["--", "-file"]) == OpenRequest(folder)
    for wrong in (["missing"], ["--tab", "--float", "."], ["--ta", "."], [".", "."]):
        with pytest.raises(SystemExit):
            parse(wrong)
    assert "not found: missing" in capsys.readouterr().err


def test_wrong_arguments_without_a_console(monkeypatch):
    shown = []
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(
        open_request.ctypes.windll.user32, "MessageBoxW", lambda *given: shown.append(given[1])
    )
    with pytest.raises(SystemExit):
        parse(["missing"])
    assert shown == ["not found: missing"]


def test_what_is_not_understood():
    for data in (b"", b"x", b"[]", b'{"other": 1}', b'{"folder": 1}', b'{"place": "tab"}'):
        assert OpenRequest.from_bytes(data) is None
    # From a newer version.
    assert OpenRequest.from_bytes(b'{"folder": "C:", "place": "new"}') == OpenRequest("C:")


ASK = """
import sys, pathlib
from roomterm.open_request import OpenRequest
from roomterm.single_instance import SingleInstance
for place in sys.argv[3:]:
    if SingleInstance(pathlib.Path(sys.argv[1])).claim(OpenRequest(sys.argv[2], place)):
        sys.exit("started by itself")
"""


def test_second_start_passes_its_request_on(tmp_path, folder):
    first = SingleInstance(tmp_path)
    assert first.claim()
    asked = []
    first.listen(asked.append)
    long = folder + "x" * 30_000  # The longest path of Windows is about that.
    others = [
        subprocess.Popen([sys.executable, "-c", ASK, str(tmp_path), path, *PLACES])
        for path in (folder, long)
    ]
    assert wait_until(lambda: all(other.poll() is not None for other in others), 20)
    assert wait_until(lambda: len(asked) == 2 * len(PLACES))
    assert [other.returncode for other in others] == [0, 0]
    for path in (folder, long):
        assert [r for r in asked if r.folder == path] == [OpenRequest(path, p) for p in PLACES]
    first.release()


def test_passing_a_request_on_does_without_qt():
    script = "import sys, roomterm.app; print([m for m in sys.modules if 'PySide' in m])"
    found = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert found.stdout.strip() == "[]", found.stderr


@pytest.fixture
def window(window):
    window.add_pane(TAB)
    assert wait_until(lambda: shells_run(window))
    return window


def folders(window):
    """As the shells tell them."""
    terminals = [dock.widget() for dock in docks(window)]
    for terminal in terminals:
        terminal.cwd = None
    assert wait_until(lambda: all(terminal.cwd for terminal in terminals))
    return [os.path.basename(terminal.cwd) for terminal in terminals]


@pytest.mark.parametrize("place", ["tab", "float", "right", "down"])
def test_places_in_the_active_window(window, folder, place):
    manager = window.manager
    manager.open_window()  # Not the active one afterwards.
    manager.bring_to_front(window)
    manager.window_activated(window)
    manager.open_request(OpenRequest(folder, place))
    first, second = pane(window, 1), pane(window, 2)
    assert folders(window)[1:] == [NAME] and len(manager.windows) == 2
    pause(30)
    assert window.focused_pane() is second
    assert second.isFloating() == (place == "float")
    corner = [dock.widget().mapToGlobal(dock.widget().rect().topLeft()) for dock in (first, second)]
    if place == "tab":
        assert group(first) == group(second) and second.isCurrentTab()
    elif place == "right":
        assert corner[0].x() < corner[1].x() and corner[0].y() == corner[1].y()
    elif place == "down":
        assert corner[0].y() < corner[1].y() and corner[0].x() == corner[1].x()


def test_the_settings_tell_the_place_unless_the_request_does(window, folder):
    manager = window.manager
    manager.open_request(OpenRequest(folder))
    assert len(manager.windows) == 2 and folders(manager.windows[-1]) == [NAME]
    settings.update({settings.OPEN_FOLDER_IN: "tab"})
    manager.window_activated(window)
    manager.open_request(OpenRequest(folder))
    assert len(manager.windows) == 2 and len(docks(window)) == 2
    manager.open_request(OpenRequest(folder, "window"))
    assert len(manager.windows) == 3
    settings.update({settings.OPEN_FOLDER_IN: "unknown"})
    manager.open_request(OpenRequest(folder))
    assert len(manager.windows) == 4
    manager.open_request(None)
    assert len(manager.windows) == 5


def test_without_a_window_there_is_a_new_one(start, folder):
    manager = start()
    manager.open_request(OpenRequest(folder, "tab"))
    assert folders(*manager.windows) == [NAME]


def test_choosing_the_place(window):
    page = GeneralPage(window.manager.profiles)
    assert page.values()[settings.OPEN_FOLDER_IN] == "window"
    page.folder_place.setCurrentIndex(page.folder_place.findData("float"))
    assert page.values()[settings.OPEN_FOLDER_IN] == "float"
    page.deleteLater()


@pytest.fixture
def registry(tmp_path):
    """A registry of its own, in a file."""
    load = ctypes.WinDLL("advapi32").RegLoadAppKeyW
    load.argtypes = (
        wintypes.LPCWSTR, ctypes.POINTER(wintypes.HKEY), wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD,
    )  # fmt: skip
    root = wintypes.HKEY()
    assert load(str(tmp_path / "registry"), ctypes.byref(root), winreg.KEY_ALL_ACCESS, 1, 0) == 0
    yield root.value
    winreg.CloseKey(root.value)


def subkeys(root, name):
    with winreg.OpenKey(root, name) as key:
        return [winreg.EnumKey(key, n) for n in range(winreg.QueryInfoKey(key)[0])]


def test_menu_of_explorer(registry):
    shell = r"Software\Classes\Directory\shell"
    winreg.CreateKey(registry, shell + r"\other").Close()
    assert explorer_menu.added_command(registry) is None
    explorer_menu.remove(registry)  # Nothing to remove yet.
    for _ in range(2):  # Again after moving the folder of RoomTerm.
        explorer_menu.add(registry)
    assert explorer_menu.added_command(registry) == explorer_menu.command()
    for name in explorer_menu.KEYS:
        assert winreg.QueryValue(registry, name) == "Open in RoomTerm"
        with winreg.OpenKey(registry, name) as key:
            assert Path(winreg.QueryValueEx(key, "Icon")[0]).is_file()
    explorer_menu.remove(registry)
    assert explorer_menu.added_command(registry) is None and subkeys(registry, shell) == ["other"]


def test_adding_and_removing_it(monkeypatch, capsys):
    """What explorer-menu.bat does, without the registry of the user."""
    added, answers, asked = [], [], []
    monkeypatch.setattr(explorer_menu, "QCoreApplication", lambda _: None)
    monkeypatch.setattr(explorer_menu, "added_command", lambda: added[-1] if added else None)
    monkeypatch.setattr(explorer_menu, "add", lambda: added.append(explorer_menu.command()))
    monkeypatch.setattr(explorer_menu, "remove", added.clear)
    monkeypatch.setattr("builtins.input", lambda text: asked.append(text) or answers.pop())
    for answer, was, now, question in (
        ("", 0, 0, "Add"), ("y", 0, 1, "Add"), ("n", 1, 1, "Remove"), ("Yes", 1, 0, "Remove"),
    ):  # fmt: skip
        assert len(added) == was
        answers.append(answer)
        explorer_menu.main()
        assert len(added) == now and asked[-1].startswith(question)
    added.append("that of another folder")
    answers.append("y")
    explorer_menu.main()
    assert asked[-1].startswith("Add") and added[-1] == explorer_menu.command()


def test_choosing_the_menu_in_the_settings(window, registry, monkeypatch, settings_file):
    for name in ("added_command", "add", "remove"):
        original = getattr(explorer_menu, name)
        monkeypatch.setattr(explorer_menu, name, lambda original=original: original(registry))

    def choose(*clicks, close=SettingsDialog.accept):
        dialog = SettingsDialog(window, window.manager.profiles)
        box = dialog.pages[0].in_explorer
        was = box.isChecked()
        for _ in clicks:
            box.click()
        close(dialog)
        return was

    command = explorer_menu.command()
    assert not choose("on", close=SettingsDialog.reject)
    assert explorer_menu.added_command() is None
    assert not choose("on")
    assert explorer_menu.added_command() == command
    assert choose()  # Shown as it is, and left alone.
    assert explorer_menu.added_command() == command
    assert choose("off")
    assert explorer_menu.added_command() is None
    # That of a RoomTerm in another folder stays until this one is chosen.
    winreg.SetValue(registry, explorer_menu.KEYS[0] + r"\command", winreg.REG_SZ, "other")
    assert not choose()
    assert explorer_menu.added_command() == "other"
    assert not choose("on")
    assert explorer_menu.added_command() == command


def test_menu_that_cannot_be_changed(window, monkeypatch, settings_file):
    def fail():
        raise PermissionError("not allowed")

    messages = []
    monkeypatch.setattr(explorer_menu, "is_added", lambda: False)
    monkeypatch.setattr(explorer_menu, "add", fail)
    monkeypatch.setattr("roomterm.settings_dialog.report", lambda *args: messages.append(args))
    dialog = SettingsDialog(window, window.manager.profiles)
    dialog.show()
    dialog.pages[0].in_explorer.click()
    dialog.accept()
    assert len(messages) == 1 and dialog.isVisible() and not settings_file.exists()


def test_command_for_explorer(folder):
    """What Python makes of it, also for a drive, whose path ends with a backslash."""
    program, options = explorer_menu.command().split(" -P -m roomterm ")
    assert Path(program.strip('"')).is_file()
    script = (
        "import sys; from roomterm.open_request import parse; print(ascii(parse(sys.argv[1:])))"
    )
    Path(folder, "json.py").write_text("raise SystemExit('imported from the folder')")
    for path in (folder, "C:\\"):
        line = f'"{sys.executable}" -P -c "{script}" {options.replace("%V", path)}'
        found = subprocess.run(line, cwd=folder, capture_output=True, text=True)
        assert found.stdout.strip() == ascii(OpenRequest(path)), found.stderr
