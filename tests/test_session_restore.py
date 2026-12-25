"""Saves and restores real windows with real shells."""

import ctypes
import json
from ctypes import wintypes
from dataclasses import replace

import pytest

from roomterm.main_window import WM_ENDSESSION, WM_QUERYENDSESSION
from roomterm.profiles import ProfileSet
from roomterm.pty_session import PtySession
from roomterm.session_store import SavedPane, SavedWindow, load_session, save_session
from common import BELOW, OTHER, RIGHT, SHELL, TAB, docks, focus, pane, shells_run
from qt_wait import pause, wait_until


@pytest.fixture
def path(tmp_path):
    return tmp_path / "session.json"


@pytest.fixture
def reopen(start):
    """Close a window, and restore it with new shells."""

    def reopen_(window, **options):
        window.close()
        (window,) = start(restore=True, **options).windows
        return window

    return reopen_


def test_layout_round_trip(window, reopen):
    first = window.add_pane(TAB)
    second = window.add_pane(RIGHT, OTHER)
    third = window.add_pane(TAB, beside=first.dockAreaWidget())
    first.setAsCurrentTab()
    fourth = window.add_pane(BELOW)
    fourth.setFloating()
    fourth.floatingDockContainer().setGeometry(200, 200, 640, 360)
    second.setWindowTitle("サーバー監視")
    window.resize(1000, 640)
    pause(100)
    width = first.dockAreaWidget().width()

    window = reopen(window)
    assert wait_until(lambda: shells_run(window))
    pause(100)
    first, second, third, fourth = (pane(window, number) for number in range(1, 5))
    assert len(window.terminals()) == 4
    assert (window.width(), window.height()) == (1000, 640)
    assert first.dockAreaWidget() is third.dockAreaWidget()
    assert first.isCurrentTab() and not third.isCurrentTab()
    assert second.dockAreaWidget() is not first.dockAreaWidget()
    assert abs(first.dockAreaWidget().width() - width) <= 2
    assert fourth.isFloating()
    assert fourth.floatingDockContainer().size().width() == 640
    assert second.windowTitle() == "サーバー監視"
    assert second.widget().profile is OTHER

    # Restored panes close like any other, and freed numbers are reused.
    third.closeDockWidget()
    assert wait_until(lambda: len(window.terminals()) == 3)
    assert window.add_pane(TAB).objectName() == "pane-3"


@pytest.mark.parametrize("floating", [False, True])
def test_focused_pane_is_restored(window, reopen, floating):
    first = window.add_pane(TAB)
    window.add_pane(RIGHT)
    if floating:
        first.setFloating()
    focus(window, first)
    window = reopen(window)
    assert window.focused_pane() is pane(window, 1)  # Known before it gets the focus.
    assert wait_until(pane(window, 1).widget().hasFocus)


def test_layout_that_names_another_pane_as_focused(window):
    """As when a shell ends in a window behind others: the library misses who comes next."""
    first = window.add_pane(TAB)
    window.add_pane(RIGHT)
    focus(window, first)
    window.manager.reopen([replace(window.state({}), focused="pane-2")])
    again = window.manager.windows[-1]
    assert wait_until(pane(again, 2).widget().hasFocus)
    pause(150)  # Nothing else takes it.
    assert pane(again, 2).widget().hasFocus() and again.focused_pane() is pane(again, 2)


def test_background_tab_starts_with_usable_size(window, reopen, monkeypatch):
    for _ in range(2):
        window.add_pane(TAB)
    sizes = []
    for name in ("start", "resize"):
        original = getattr(PtySession, name)

        def spy(self, cols, rows, original=original):
            sizes.append((cols, rows))
            original(self, cols, rows)

        monkeypatch.setattr(PtySession, name, spy)
    window = reopen(window)
    assert wait_until(lambda: shells_run(window))
    pause(200)
    assert min(cols for cols, _ in sizes) >= 40
    assert min(rows for _, rows in sizes) >= 10


def test_removed_profile_falls_back_to_default(window, reopen):
    window.add_pane(TAB, OTHER)
    window = reopen(window, profiles=ProfileSet([SHELL], SHELL))
    assert window.terminals()[0].profile is SHELL


def test_panes_open_without_a_usable_layout(start, path):
    panes = [SavedPane(f"pane-{number}", "Shell", "Shell") for number in (1, 2)]
    save_session(path, [SavedWindow(b"junk", b"junk", panes)])
    manager = start(restore=True)
    (window,) = manager.windows
    assert wait_until(lambda: shells_run(window))
    assert len(docks(window)) == 2 and not any(dock.isClosed() for dock in docks(window))

    window.close()  # Now with one that the layout does not know.
    data = json.loads(path.read_text(encoding="utf-8"))
    data["windows"][0]["panes"].append({"id": "pane-9", "title": "Extra", "profile": "Shell"})
    path.write_text(json.dumps(data), encoding="utf-8")
    (window,) = start(restore=True).windows
    assert wait_until(lambda: len(window.terminals()) == 3 and shells_run(window))
    assert not pane(window, 9).isClosed()


def test_maximized_window_keeps_its_normal_size(window, reopen):
    window.add_pane(TAB)
    window.setGeometry(200, 160, 900, 600)
    window.showMaximized()
    for ms in (0, 50):  # Qt notices the frame only after a moment.
        window = reopen(window)
        pause(ms)
        assert window.isMaximized()
    window.showNormal()
    assert wait_until(lambda: window.geometry().getRect() == (200, 160, 900, 600))


def test_nothing_to_restore(start, path):
    manager = start()
    assert not manager.restore()
    manager.create_window().close()  # Closed with no panes left.
    assert path.is_file()
    assert not start().restore()


@pytest.mark.parametrize("content", [
    b"", b"{", b"[]", b"\xff\xfe", b'{"version": 99}', b'{"version": 2}',
    b'{"version": 1, "panes": [{}]}', b'{"version": 1, "panes": [5]}',
])  # fmt: skip
def test_broken_file_is_set_aside(path, content):
    path.write_bytes(content)
    assert load_session(path) == []
    assert not path.exists()
    assert path.with_name("session.json.broken").read_bytes() == content


def test_files_of_earlier_versions_are_read(path):
    window = SavedWindow(b"geometry", b"state", [SavedPane("pane-1", "Shell", "Shell")], "pane-1")
    save_session(path, [window])
    (data,) = json.loads(path.read_text(encoding="utf-8"))["windows"]
    del data["name"]
    for content in ({"version": 1, **data}, {"version": 2, "windows": [data]}):
        path.write_text(json.dumps(content), encoding="utf-8")
        assert load_session(path) == [window]


def test_panes_of_a_later_version_are_read(path):
    window = SavedWindow(b"geometry", b"state", [SavedPane("pane-1", "Shell", "Shell")])
    save_session(path, [window])
    data = json.loads(path.read_text(encoding="utf-8"))
    data["windows"][0]["panes"][0]["future"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_session(path) == [window]


def test_logging_off_saves_before_anything_is_closed(start, path):
    """A detached window refuses to be closed by Qt, which then leaves the others open."""
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    manager = start()
    manager.open_window()
    window, = manager.windows
    window.add_pane(RIGHT).setFloating()
    floating, = window.dock_manager.floatingWidgets()
    assert not path.exists()
    assert send(int(floating.winId()), WM_QUERYENDSESSION, 0, 0) == 1
    assert [pane.id for pane in load_session(path)[0].panes] == ["pane-1", "pane-2"]
    send(int(floating.winId()), WM_ENDSESSION, 0, 0)  # Another program objected.
    assert len(docks(window)) == 2
