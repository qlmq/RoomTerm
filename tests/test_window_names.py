"""Naming windows, to tell them apart in the taskbar."""

import pytest
from PySide6.QtWidgets import QInputDialog

from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.session_dialog import SessionDialog
from roomterm.session_store import window_from_json, window_to_json
from roomterm.window_manager import WindowManager
from qt_wait import pause

SHELL = ShellProfile("Shell", ["cmd.exe"])
PROFILES = ProfileSet([SHELL], SHELL)


@pytest.fixture
def start(tmp_path):
    managers = []

    def start_():
        managers.append(WindowManager(PROFILES, tmp_path / "session.json"))
        return managers[-1]

    yield start_
    for manager in managers:
        manager.quit()
    pause(300)


@pytest.fixture
def rename(monkeypatch):
    """Rename a window by its command. Returns the name the dialog offered."""

    def rename_(window, answer):
        offered = []

        def get_text(*_, text):
            offered.append(text)
            return answer or "", answer is not None

        monkeypatch.setattr(QInputDialog, "getText", get_text)
        window._commands["rename_window"].trigger()
        return offered[0]

    return rename_


def test_name_is_the_title(start, rename):
    manager = start()
    manager.open_window()
    window = manager.windows[0]
    assert window._commands["rename_window"] in window.title_bar._logo.menu().actions()
    assert rename(window, " サーバー ") == ""
    assert window.windowTitle() == "サーバー - RoomTerm"
    assert rename(window, None) == "サーバー"  # Cancelled.
    assert window.windowTitle() == "サーバー - RoomTerm"
    rename(window, "")
    assert window.windowTitle() == "RoomTerm"


def test_own_name_goes_before_that_of_the_session(start, rename):
    manager = start()
    manager.open_window()
    window = manager.windows[0]
    manager.name_window(window, "Work")
    assert window.windowTitle() == "Work - RoomTerm"
    assert rename(window, "Server") == ""
    manager.rename_session(window.session, "Play")
    assert window.windowTitle() == "Server - RoomTerm"
    rename(window, "")
    assert window.windowTitle() == "Play - RoomTerm"


def test_names_come_back(start, rename):
    manager = start()
    for name in ("One", "Two"):
        manager.open_window()
        rename(manager.windows[-1], name)
    manager.quit()
    pause(300)

    manager = start()
    assert manager.restore()
    assert {w.windowTitle() for w in manager.windows} == {"One - RoomTerm", "Two - RoomTerm"}
    dialog = SessionDialog(manager.windows[-1], manager)
    sections = [dialog.tree.topLevelItem(n) for n in range(dialog.tree.topLevelItemCount())]
    opened, _, automatic = ([s.child(n).text(0) for n in range(s.childCount())] for s in sections)
    assert set(opened) == {"One", "Two"}
    assert [set(text.split(", ")) for text in automatic] == [{"One", "Two"}]
    dialog.search.setText("two")
    assert dialog.current().name == "Two"
    dialog.reject()
    (session,) = manager.library.sessions()
    manager.open_session(session)
    assert len(manager.windows) == 4
    assert {w.name for w in manager.windows[-2:]} == {"One", "Two"}


def test_windows_saved_without_a_name_can_be_read(start):
    manager = start()
    manager.open_window()
    (state,) = manager.states()
    data = window_to_json(state)
    assert window_from_json(data) == state
    del data["name"]
    assert window_from_json(data) == state
