"""Saves and restores real windows with real shells; needs a display."""

import json

import PySide6QtAds as ads
import pytest

from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.pty_session import PtySession
from roomterm.session_store import SavedPane, SavedWindow, load_session, save_session
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["powershell.exe", "-NoLogo", "-NoProfile"])
OTHER = ShellProfile("Other", ["cmd.exe"])
PROFILES = ProfileSet([SHELL, OTHER], SHELL)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "RoomTerm" / "session.json"


@pytest.fixture
def open_window(path):
    windows = []

    def open_(profiles=PROFILES, restore=False):
        manager = WindowManager(profiles, path)
        if restore:
            assert manager.restore()
        window = manager.windows[0] if restore else manager.create_window()
        windows.append(window)
        return window

    yield open_
    for window in windows:
        window.close()
    pause(300)


def pane(window, pane_id):
    return window.dock_manager.findDockWidget(pane_id)


def shells_running(window):
    return all(t.session.pid for t in window.terminals())


def close(window):
    window.close()
    pause(300)


def test_layout_round_trip(open_window):
    window = open_window()
    first = window.add_pane(ads.CenterDockWidgetArea)
    window.show()
    second = window.add_pane(ads.RightDockWidgetArea, OTHER)
    third = window.add_pane(ads.CenterDockWidgetArea)
    window.dock_manager.addDockWidgetTabToArea(third, first.dockAreaWidget())
    first.setAsCurrentTab()
    fourth = window.add_pane(ads.BottomDockWidgetArea)
    fourth.setFloating()
    fourth.floatingDockContainer().setGeometry(200, 200, 640, 360)
    second.setWindowTitle("サーバー監視")
    window.resize(1000, 640)
    pause(300)
    first_size = first.dockAreaWidget().size()
    assert wait_until(lambda: shells_running(window))
    close(window)

    window = open_window(restore=True)
    window.show()
    assert wait_until(lambda: shells_running(window))
    first, second, third, fourth = (pane(window, f"pane-{n}") for n in range(1, 5))
    assert len(window.terminals()) == 4
    assert (window.width(), window.height()) == (1000, 640)
    assert first.dockAreaWidget() is third.dockAreaWidget()
    assert first.isCurrentTab() and not third.isCurrentTab()
    assert second.dockAreaWidget() is not first.dockAreaWidget()
    restored_size = first.dockAreaWidget().size()
    assert abs(restored_size.width() - first_size.width()) <= 2
    assert fourth.isFloating()
    assert fourth.floatingDockContainer().size().width() == 640
    assert second.windowTitle() == "サーバー監視"
    assert second.widget().profile is OTHER

    # Restored panes close like any other, and freed numbers are reused.
    third.closeDockWidget()
    assert wait_until(lambda: len(window.terminals()) == 3)
    assert window.add_pane(ads.CenterDockWidgetArea).objectName() == "pane-3"


@pytest.mark.parametrize("floating", [False, True])
def test_focused_pane_is_restored(open_window, floating):
    window = open_window()
    first = window.add_pane(ads.CenterDockWidgetArea)
    window.add_pane(ads.RightDockWidgetArea)
    if floating:
        first.setFloating()
    window.show()
    pause(300)
    window._activate_pane(first)
    assert wait_until(lambda: window.focused_pane() is first)
    close(window)

    window = open_window(restore=True)
    window.show()
    assert wait_until(
        lambda: window.focused_pane() is pane(window, "pane-1")
    )


def test_background_tab_starts_with_usable_size(open_window, monkeypatch):
    window = open_window()
    first = window.add_pane(ads.CenterDockWidgetArea)
    second = window.add_pane(ads.CenterDockWidgetArea)
    window.dock_manager.addDockWidgetTabToArea(second, first.dockAreaWidget())
    window.show()
    close(window)

    sizes = []
    for name in ("start", "resize"):
        original = getattr(PtySession, name)

        def spy(self, cols, rows, original=original):
            sizes.append((cols, rows))
            original(self, cols, rows)

        monkeypatch.setattr(PtySession, name, spy)
    window = open_window(restore=True)
    window.show()
    assert wait_until(lambda: shells_running(window))
    pause(300)
    assert min(cols for cols, _ in sizes) >= 40
    assert min(rows for _, rows in sizes) >= 10


def test_removed_profile_falls_back_to_default(open_window):
    window = open_window()
    window.add_pane(ads.CenterDockWidgetArea, OTHER)
    close(window)
    window = open_window(ProfileSet([SHELL], SHELL), restore=True)
    assert window.terminals()[0].profile is SHELL


def test_unusable_dock_state_still_opens_every_pane(open_window, path):
    panes = [SavedPane(f"pane-{n}", f"Shell {n}", "Shell") for n in (1, 2)]
    save_session(path, [SavedWindow(b"junk", b"junk", panes)])
    window = open_window(restore=True)
    window.show()
    assert wait_until(lambda: shells_running(window))
    assert not any(d.isClosed() for d in window.dock_manager.dockWidgetsMap().values())


def test_pane_missing_from_dock_state_is_shown(open_window, path):
    window = open_window()
    window.add_pane(ads.CenterDockWidgetArea)
    window.show()
    close(window)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["windows"][0]["panes"].append({"id": "pane-9", "title": "Extra", "profile": "Shell"})
    path.write_text(json.dumps(data), encoding="utf-8")
    window = open_window(restore=True)
    window.show()
    assert wait_until(lambda: len(window.terminals()) == 2 and shells_running(window))
    assert not pane(window, "pane-9").isClosed()


def test_nothing_to_restore(open_window, path):
    assert not WindowManager(PROFILES, path).restore()
    close(open_window())  # Closed with no panes left.
    assert path.is_file()
    assert not WindowManager(PROFILES, path).restore()


@pytest.mark.parametrize(
    "content", [b"", b"{", b"[]", b"\xff\xfe", b'{"version": 99}', b'{"version": 1, "panes": [{}]}', b'{"version": 2}']
)
def test_broken_file_is_set_aside(path, content):
    path.parent.mkdir()
    path.write_bytes(content)
    assert load_session(path) == []
    assert not path.exists()
    assert path.with_name("session.json.broken").read_bytes() == content


def test_single_window_file_of_version_1_is_read(path):
    window = SavedWindow(b"geometry", b"state", [SavedPane("pane-1", "Shell", "Shell")], "pane-1")
    save_session(path, [window])
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({"version": 1, **data["windows"][0]}), encoding="utf-8")
    assert load_session(path) == [window]
