import json

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QToolButton

from roomterm import i18n
from roomterm.settings_dialog import SettingsDialog
from roomterm.translation_check import problems
from common import toolbar_items


@pytest.fixture(autouse=True)
def english_afterwards():
    yield
    i18n.load("en")


def tool_tips(window):
    buttons = toolbar_items(window).values()
    tips = [button.toolTip() for button in buttons if isinstance(button, QToolButton)]
    return tips[2:]  # Without the shells.


def test_translation_files_are_complete():
    assert problems() == []


def test_english_is_the_default():
    assert i18n.saved_language() == "en"
    assert i18n.load(i18n.saved_language()) is None
    assert i18n.tr("Split right") == "Split right"
    assert list(i18n.languages())[0] == "en"


def test_japanese_covers_app_and_docking_library(start):
    assert tool_tips(start().create_window())[0] == "Split right (Ctrl+Shift+D)"
    assert i18n.load("ja") is None
    assert tool_tips(start().create_window())[0] == "右に分割 (Ctrl+Shift+D)"
    assert QCoreApplication.translate("ads::CDockWidgetTab", "Detach") == "切り離す"
    assert QCoreApplication.translate("Other", "Detach") == "Detach"
    assert i18n.tr("not translated") == "not translated"


def test_choosing_a_language_saves_it(window, settings_file):
    dialog = SettingsDialog(window, window.manager.profiles)
    language = dialog.pages[0].language
    assert language.currentText() == "English"
    language.setCurrentText("日本語")
    dialog.reject()
    assert i18n.saved_language() == "en"
    dialog.accept()
    assert json.loads(settings_file.read_text(encoding="utf-8"))["language"] == "ja"
    assert i18n.saved_language() == "ja"


def test_added_file_becomes_a_language_and_bad_ones_do_not_break(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "TRANSLATIONS_DIR", tmp_path)
    (tmp_path / "xx.json").write_text('{"_language": "Xx", "Close": "X"}')
    (tmp_path / "bad.json").write_text("{oops")
    (tmp_path / "list.json").write_text("[]")
    assert i18n.languages() == {"en": "English", "xx": "Xx"}
    assert i18n.load("xx") is None
    assert i18n.tr("Close") == "X"
    for code in ("bad", "list", "missing"):
        assert i18n.load(code)
        assert i18n.tr("Close") == "Close"


def test_broken_settings_file_is_set_aside(settings_file):
    settings_file.parent.mkdir()
    settings_file.write_text("{oops")
    assert i18n.saved_language() == "en"
    assert settings_file.with_name("settings.json.broken").exists()
