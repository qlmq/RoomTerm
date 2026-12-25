"""Windows go back to their virtual desktops. The desktop of the tests has no taskbar, which
tells about them, so all but the first test has a stand-in for it."""

import ctypes
import uuid
from dataclasses import replace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from roomterm import virtual_desktops
from roomterm.main_window import MainWindow
from roomterm.session_store import load_session, window_from_json, window_to_json
from common import RIGHT, TAB, focus, pane
from qt_wait import pause, wait_until

HERE, THERE, GONE = (str(uuid.UUID(int=n)) for n in (1, 2, 3))


def test_nothing_is_known_without_a_taskbar(window):
    handle = int(window.winId())
    for _ in range(2):  # The second time without what failed.
        assert virtual_desktops.desktop_of(handle) == virtual_desktops.current() == ""
        assert virtual_desktops.is_in_view(handle)
    assert window.state({}).desktop == ""


class Taskbar:
    """Two desktops, of which `here` is showing."""

    def __init__(self):
        self.here = HERE
        self.places = {}
        self.delay = 2  # How often a new window is not known yet.
        self.shown, self.activated = [], []

    def call(self, index, window, argument):
        if not ctypes.windll.user32.IsWindowVisible(window):
            return False
        waits, desktop = self.places.setdefault(window, [self.delay, self.here])
        if index == virtual_desktops._MOVE:
            target = str(uuid.UUID(bytes_le=bytes(argument.data)))
            if waits or target == GONE:
                return False
            self.places[window][1] = target
        elif index == virtual_desktops._GET_DESKTOP:
            if waits:
                self.places[window][0] -= 1  # Tells the ID 0.
            else:
                argument.data[:] = uuid.UUID(desktop).bytes_le
        else:
            argument.value = desktop == self.here
        return True

    def desktops(self, manager):
        return {window.name: window.desktop for window in manager.windows}


def is_cloaked(window):
    value = ctypes.c_int()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(int(window.winId()), 14, ctypes.byref(value), 4)
    return bool(value)


@pytest.fixture
def taskbar(monkeypatch):
    taskbar = Taskbar()
    monkeypatch.setattr(virtual_desktops, "_call", taskbar.call)

    def show(window, run=QWidget.show):
        floating = window.dock_manager.floatingWidgets()  # Seen before the window itself.
        taskbar.shown.append((window.name, *map(is_cloaked, (window, *floating))))
        run(window)

    def activate(window, run=QWidget.activateWindow):
        taskbar.activated.append(window.name)
        run(window)

    monkeypatch.setattr(MainWindow, "show", show)
    monkeypatch.setattr(MainWindow, "activateWindow", activate)
    taskbar.other = QWidget()  # As of another program: tells which desktop is showing.
    taskbar.other.show()
    taskbar.places[int(taskbar.other.winId())] = [0, HERE]
    return taskbar


def move(window, desktop):
    """As the user does."""
    assert wait_until(lambda: window.desktop)
    virtual_desktops._call(
        virtual_desktops._MOVE, int(window.winId()), virtual_desktops._Guid.of(desktop)
    )


@pytest.fixture
def restart(start, taskbar):
    """Opens windows on these desktops, and restores them all."""

    def restart(**desktops):
        manager = start()
        for name, desktop in desktops.items():
            window = manager.create_window()
            window.add_pane(TAB)
            window.name = name
            window.resize(720, 430)
            window.show()
            move(window, desktop)
        manager.windows.sort(key=lambda window: list(desktops).index(window.name))
        manager.quit()
        taskbar.shown.clear()
        taskbar.activated.clear()
        manager = start(restore=True)
        pause(50)
        return manager

    return restart


def test_windows_return_to_their_desktops(restart, taskbar):
    # The one used last is elsewhere: activating it would switch to its desktop.
    manager = restart(one=HERE, two=THERE)
    assert taskbar.desktops(manager) == {"one": HERE, "two": THERE}
    assert set(taskbar.activated) == {"one"} and manager.windows[-1].name == "one"
    # The other was not seen here before.
    assert taskbar.shown == [("one", False), ("two", True)]
    assert not any(is_cloaked(window) for window in manager.windows)
    assert all(window.size().toTuple() == (720, 430) for window in manager.windows)
    # Each has the keyboard in its pane once the user comes to it.
    assert all(window.focusWidget() is window.terminals()[0] for window in manager.windows)


def test_the_last_one_is_activated_if_all_are_elsewhere(restart, taskbar):
    manager = restart(one=THERE, two=THERE)
    assert set(taskbar.activated) == {"two"} and manager.windows[-1].name == "two"


def test_restoring_onto_an_empty_desktop(restart, taskbar):
    """It is not known which one is showing then."""
    taskbar.other.hide()
    manager = restart(one=HERE, two=THERE)
    assert taskbar.desktops(manager) == {"one": HERE, "two": THERE}
    assert set(taskbar.activated) == {"one"} and manager.windows[-1].name == "one"


def test_a_window_is_activated_without_a_pane_used_last(start, taskbar):
    manager = start()
    manager.open_window()
    state = replace(manager.windows[0].state({}), focused=None, name="one", desktop=THERE)
    taskbar.activated.clear()
    manager.reopen([state])
    manager.windows[-1]._last_focused = ""
    pause(50)
    assert taskbar.activated == ["one"]


def test_windows_stay_here_if_their_desktop_is_gone(restart, start, taskbar, tmp_path):
    manager = restart(one=THERE, two=HERE)
    path = tmp_path / "session.json"
    manager.quit()
    path.write_text(path.read_text(encoding="utf-8").replace(THERE, GONE), encoding="utf-8")
    manager = start(restore=True)
    assert taskbar.desktops(manager) == {"one": HERE, "two": HERE}
    assert not any(is_cloaked(window) for window in manager.windows)


def test_detached_windows_go_with_their_main_window(restart, start, taskbar, tmp_path):
    manager = restart(one=THERE)
    window, = manager.windows
    dock = window.add_pane(RIGHT)
    dock.setFloating()
    pause(30)
    manager.quit()
    taskbar.shown.clear()
    assert load_session(tmp_path / "session.json")[0].desktop == THERE
    window, = start(restore=True).windows
    assert pane(window, 2).isInFloatingContainer()
    assert taskbar.shown == [("one", True, True)]


def test_maximized_windows_return_without_being_activated(restart, start):
    manager = restart(one=HERE, two=THERE)
    window, = (window for window in manager.windows if window.name == "two")
    window.showMaximized()
    pause(30)
    manager.quit()
    activated = []
    connection = QApplication.instance().focusWindowChanged.connect(activated.append)
    manager = start(restore=True)
    pause(50)
    QApplication.instance().disconnect(connection)
    one, two = sorted(manager.windows, key=lambda window: window.name)
    assert ctypes.windll.user32.IsZoomed(int(two.winId())) and two.isMaximized()
    assert one.windowHandle() in activated and two.windowHandle() not in activated
    two.activateWindow()  # As when the user comes to it.
    assert wait_until(two.isActiveWindow)


def test_the_pane_used_last_is_kept_elsewhere(restart, start):
    """Activating the window would focus another pane, as that one is detached."""
    manager = restart(one=THERE, two=HERE)
    window, = (window for window in manager.windows if window.name == "one")
    window.add_pane(RIGHT)
    pane(window, 1).setFloating()
    focus(window, pane(window, 1))
    manager.quit()
    manager = start(restore=True)
    pause(50)
    window, = (window for window in manager.windows if window.name == "one")
    assert window.focused_pane() is pane(window, 1)
    assert pane(window, 1).window().focusWidget() is pane(window, 1).widget()
    focus(window, pane(window, 2))  # Followed again.


def test_saving_while_windows_are_activated(start, taskbar, monkeypatch):
    """Messages of Windows come while the taskbar is asked."""
    manager = start()
    for name in ("one", "two", "three"):
        manager.open_window()
        manager.windows[-1].name = name

    def call(*args):
        manager.window_activated(manager.windows[0])
        return taskbar.call(*args)

    monkeypatch.setattr(virtual_desktops, "_call", call)
    assert [state.name for state in manager.states()] == ["one", "two", "three"]


def test_opening_a_session_again(start, taskbar):
    """Its windows come to the front where they are."""
    manager = start()
    for name, desktop in (("one", HERE), ("two", THERE)):
        manager.open_window()
        manager.windows[-1].name = name
        move(manager.windows[-1], desktop)
    session = manager.save_all("both")
    taskbar.activated.clear()
    manager.open_session(session)
    pause(50)
    assert taskbar.activated == ["one"] and len(manager.windows) == 2
    two, = (window for window in manager.windows if window.name == "two")
    two.close()
    taskbar.shown.clear()
    manager.open_session(session)
    pause(50)
    assert taskbar.shown == [("two", True)]
    assert taskbar.desktops(manager) == {"one": HERE, "two": THERE}
    taskbar.here = THERE
    taskbar.activated.clear()
    manager.open_session(session)
    pause(50)
    assert taskbar.activated == ["two"]


@pytest.mark.parametrize("desktop", [None, "", "x", 1])
def test_sessions_without_a_usable_desktop(start, taskbar, desktop):
    manager = start()
    manager.open_window()
    data = window_to_json(manager.windows[0].state({})) | {"desktop": desktop}
    if desktop is None:
        del data["desktop"]  # From before it was saved.
    manager.reopen([window_from_json(data)])
    assert len(manager.windows) == 2 and manager.windows[-1].isVisible()
    assert wait_until(lambda: manager.windows[-1].desktop == HERE)
