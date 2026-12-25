import gc

import pytest
from PySide6.QtCore import QEvent, QMimeData, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from common import PROFILES
from hidden_desktop import hide_windows
from roomterm.app import configure_qt


def pytest_addoption(parser):
    parser.addoption("--visible", action="store_true", help="show the windows of the tests")


def pytest_configure(config):
    if not config.getoption("--visible"):
        hide_windows()


@pytest.fixture(scope="session", autouse=True)
def app():
    configure_qt()
    app = QApplication.instance() or QApplication([])
    from roomterm import theme

    theme.apply(app)
    yield app


@pytest.fixture(autouse=True)
def no_leftovers(app):
    """Widgets that stay would slow down the later tests: each new style is for all."""
    yield
    if app.mouseButtons():  # QTest does not release the button after a double-click.
        QTest.mouseRelease(QWidget(), Qt.MouseButton.LeftButton)
        assert not app.mouseButtons()
    for widget in app.topLevelWidgets():
        widget.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()  # Crashes here rather than anywhere later. See MainWindow._docks.


@pytest.fixture(autouse=True)
def settings_file(tmp_path, monkeypatch):
    """Keep tests away from the real data/ folder."""
    from roomterm import paths

    path = tmp_path / "data" / "settings.json"
    monkeypatch.setattr(paths, "SETTINGS_FILE", path)
    monkeypatch.setattr(paths, "USER_PROFILES_FILE", path.with_name("profiles.json"))
    monkeypatch.setattr(paths, "PASTED_IMAGES_DIR", path.with_name("pasted-images"))
    return path


class Clipboard:
    def __init__(self):
        self.setText("")

    def setText(self, text):
        self._data = QMimeData()
        self._data.setText(text)

    def text(self):
        return self._data.text()

    def mimeData(self):
        return self._data


@pytest.fixture(autouse=True)
def clipboard(monkeypatch):
    """Keep tests away from the user's clipboard."""
    clipboard = Clipboard()
    monkeypatch.setattr(QGuiApplication, "clipboard", lambda: clipboard)
    return clipboard


@pytest.fixture(autouse=True)
def no_history(monkeypatch):
    """Keep what is typed into PowerShell out of the user's history of commands."""
    from roomterm import shell_integration

    command = "Set-PSReadLineOption -HistorySaveStyle SaveNothing; " + shell_integration._POWERSHELL
    monkeypatch.setattr(shell_integration, "_POWERSHELL", command)


@pytest.fixture(autouse=True)
def no_messages(monkeypatch):
    """Nobody would see a message and answer it: fail at once unless a test expects it."""
    for name in ("critical", "information", "question", "warning"):
        def unexpected(_parent, _title, text, *_, name=name):
            pytest.fail(f"unexpected {name}: {text}")

        monkeypatch.setattr(QMessageBox, name, unexpected)


@pytest.fixture
def start(tmp_path):
    """Starts RoomTerm, as often as a test needs it, with the windows saved in one place.
    Returns the window manager."""
    from roomterm.window_manager import WindowManager

    managers = []

    def start_(profiles=PROFILES, restore=False, is_elevated=False):
        path = None if is_elevated else tmp_path / "session.json"
        manager = WindowManager(profiles, path, is_elevated)
        managers.append(manager)
        if restore:
            assert manager.restore()
        return manager

    yield start_
    for manager in managers:
        manager.is_windows_ending = True  # Nothing is asked.
        for window in list(manager.windows):
            window.close()


@pytest.fixture
def window(start):
    """A window without panes."""
    window = start().create_window()
    window.resize(1000, 600)
    window.show()
    return window
