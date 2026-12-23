import pytest
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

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
def settings_file(tmp_path, monkeypatch):
    """Keep tests away from the real data/ folder."""
    from roomterm import paths

    path = tmp_path / "data" / "settings.json"
    monkeypatch.setattr(paths, "SETTINGS_FILE", path)
    monkeypatch.setattr(paths, "USER_PROFILES_FILE", path.with_name("profiles.json"))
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
