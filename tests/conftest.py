import pytest
from PySide6 import QtWebEngineWidgets  # noqa: F401  Must precede QApplication.
from PySide6.QtWidgets import QApplication

from roomterm.app import configure_qt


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
