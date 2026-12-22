"""The session manager: named sessions, automatic ones, and its window."""

import PySide6QtAds as ads
import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox

from roomterm import session_library
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.session_dialog import SessionDialog
from roomterm.session_library import EXIT, NAMED, REGULAR, WINDOW_CLOSED, SessionLibrary
from roomterm.session_store import SavedPane, SavedWindow
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["cmd.exe"])


def window_with(title, **pane):
    return SavedWindow(b"g", b"s", [SavedPane("pane-1", title, "Shell", **pane)])


# The library alone.


@pytest.fixture
def library(tmp_path):
    return SessionLibrary(tmp_path / "sessions")


def test_only_the_latest_automatic_sessions_stay(library):
    named = library.add(NAMED, [window_with("mine")], "Mine")
    library.add(EXIT, [window_with("exit")])
    for number in range(session_library.MAX_AUTOMATIC + 3):
        library.add(REGULAR, [window_with(str(number))])
    titles = [s.windows[0].panes[0].title for s in library.sessions() if s.kind == REGULAR]
    assert titles == [str(n) for n in range(12, 2, -1)]
    assert {s.kind for s in library.sessions()} == {NAMED, EXIT, REGULAR}
    assert library.get(named.id) == named


def test_unchanged_automatic_session_is_kept_once(library):
    first = library.add(REGULAR, [window_with("a")])
    second = library.add(REGULAR, [window_with("a")])
    assert [s.id for s in library.sessions()] == [second.id] != [first.id]
    assert library.add(REGULAR, [SavedWindow(b"g", b"s")]) is None  # No panes.


def test_naming_an_automatic_session_keeps_it(library):
    session = library.add(REGULAR, [window_with("a"), window_with("b")])
    library.rename(session.id, "Mine")
    kept = library.get(session.id)
    assert (kept.kind, kept.name, kept.windows) == (NAMED, "Mine", session.windows)


def test_unusable_file_is_set_aside(library, tmp_path):
    session = library.add(NAMED, [window_with("a")], "Mine")
    for name in ("bad", "old"):
        (tmp_path / "sessions" / f"{name}.json").write_text('{"version": 0}' if name == "old" else "{")
    assert library.sessions() == [session]
    assert len(list((tmp_path / "sessions").glob("*.broken"))) == 2


# With windows.


@pytest.fixture
def start(tmp_path):
    managers = []

    def start_(restore=False):
        manager = WindowManager(ProfileSet([SHELL], SHELL), tmp_path / "session.json")
        managers.append(manager)
        if restore:
            assert manager.restore()
        else:
            manager.open_window()
        pause(200)
        return manager

    yield start_
    for manager in managers:
        manager.quit()
    pause(300)


def named(manager):
    return [s for s in manager.library.sessions() if s.kind == NAMED]


def kinds(manager):
    return sorted(s.kind for s in manager.library.sessions())


def test_named_window_is_updated_across_restarts(start):
    manager = start()
    window = manager.windows[0]
    manager.name_window(window, "Work")
    assert window.windowTitle() == "Work - RoomTerm"
    window.add_pane(ads.RightDockWidgetArea)
    manager.autosave()
    assert len(named(manager)[0].windows[0].panes) == 2
    manager.quit(restart=True)
    assert kinds(manager) == [NAMED]
    pause(300)

    manager = start(restore=True)
    window = manager.windows[0]
    assert window.windowTitle() == "Work - RoomTerm"
    window.add_pane(ads.RightDockWidgetArea)
    window.close()
    assert len(named(manager)) == 1 and len(named(manager)[0].windows[0].panes) == 3


def test_window_without_panes_does_not_empty_its_session(start):
    manager = start()
    window = manager.windows[0]
    manager.name_window(window, "Work")
    window.close_current_pane()
    pause(200)
    assert not window.terminals()
    window.close()
    assert len(named(manager)[0].windows[0].panes) == 1


def test_opening_a_named_session_twice_shows_its_window(start):
    manager = start()
    manager.name_window(manager.windows[0], "Work")
    manager.open_window()
    session, first = named(manager)[0], manager.windows[0]
    manager.open_session(session)
    assert len(manager.windows) == 2
    first.close()
    manager.open_session(session)
    assert len(manager.windows) == 2
    assert manager.windows[-1].session == session.id


def test_history_is_kept_and_opens_as_new_windows(start):
    manager = start()
    manager.name_window(manager.windows[0], "Work")
    manager.open_window()
    manager.windows[0].close()
    manager._history_timer.timeout.emit()
    assert kinds(manager) == [NAMED, REGULAR, WINDOW_CLOSED]
    closed = next(s for s in manager.library.sessions() if s.kind == WINDOW_CLOSED)
    manager.open_session(closed)
    # An old state must not replace the named session.
    assert [window.session for window in manager.windows] == [None, None]
    manager.quit()
    assert kinds(manager) == [EXIT, NAMED, REGULAR, WINDOW_CLOSED]


def test_running_conversation_is_not_opened_again(start, tmp_path, monkeypatch):
    manager = start()
    folder = str(tmp_path)
    command = "claude --resume 1"
    monkeypatch.setattr("roomterm.pty_session.PtySession.write", lambda *_: None)
    saved = manager.library.add(REGULAR, [window_with("a", cwd=folder, command=command)])
    manager.open_session(saved)
    assert manager.windows[-1].terminals()[0].pending_command() == command
    manager.open_session(saved)
    assert manager.windows[-1].terminals()[0].pending_command() is None
    assert manager.windows[-1].terminals()[0].cwd == folder


# The dialog.


def rows(dialog):
    """The entries shown, by section."""
    result = {}
    for n in range(dialog.tree.topLevelItemCount()):
        section = dialog.tree.topLevelItem(n)
        if not section.isHidden():
            children = [section.child(row) for row in range(section.childCount())]
            result[section.text(0)] = [c.text(0) for c in children if not c.isHidden()]
    return result


def answer(monkeypatch, name):
    monkeypatch.setattr(QInputDialog, "getText", lambda *_, **__: (name, True))


def test_dialog(start, monkeypatch):
    manager = start()
    manager.open_window()
    first, second = manager.windows
    manager.library.add(EXIT, [window_with("Shell (2)", cwd=r"C:\Dev\Project", command="claude")])
    dialog = SessionDialog(second, manager)
    assert rows(dialog) == {"Open windows": ["Shell", "Shell"], "Saved automatically": ["Project"]}
    assert dialog.current() is second
    assert dialog.open_button.text() == "Switch to" and not dialog.delete_button.isEnabled()

    answer(monkeypatch, " Work ")
    dialog.name_current()
    assert rows(dialog)["Saved sessions"] == ["Work"]
    assert rows(dialog)["Open windows"] == ["Work", "Shell"]
    assert dialog.current() is second and dialog.name_button.text() == "Rename..."
    answer(monkeypatch, "Play")
    dialog.name_current()
    assert [s.name for s in named(manager)] == ["Play"]
    assert second.windowTitle() == "Play - RoomTerm"

    dialog.search.setText("project shell")
    assert rows(dialog) == {"Saved automatically": ["Project"]}
    assert dialog.current().kind == EXIT and dialog.open_button.text() == "Open"
    dialog.search.setText("play")
    dialog._select(named(manager)[0])
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    dialog.delete_current()
    assert named(manager)
    dialog._select(named(manager)[0])
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    dialog.delete_current()
    assert not named(manager) and second.session is None

    dialog.search.clear()
    dialog._select(first)
    dialog.open_current()
    assert not dialog.isVisible()
    assert wait_until(lambda: manager.windows[-1] is first and first.isActiveWindow())
    dialog.deleteLater()
