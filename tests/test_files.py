"""Reading and writing the files in data/ while other programs use them too."""

import msvcrt
import threading
import time
from contextlib import contextmanager

import pytest

from roomterm import settings


@contextmanager
def held(path):
    """Another program has the file open, and lets nobody read or replace it."""
    with path.open("rb+") as file:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        yield
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def names(folder):
    return [path.name for path in folder.iterdir()]


def test_file_that_another_program_has_for_a_moment(settings_file):
    settings.update({"font_size": 20})
    is_held = threading.Event()

    def hold():
        with held(settings_file):
            is_held.set()
            time.sleep(0.1)

    for act in (
        lambda: settings.get("font_size", 12) == 20,
        lambda: settings.update({"tab_height": 30}) is None,
    ):
        is_held.clear()
        thread = threading.Thread(target=hold)
        thread.start()
        is_held.wait()
        assert act()
        thread.join()
    assert settings.get("font_size", 12) == 20 and settings.get("tab_height", 0) == 30
    assert names(settings_file.parent) == ["settings.json"]


def test_settings_that_cannot_be_read_are_not_replaced(settings_file):
    settings.update({"font_size": 20})
    with held(settings_file):
        assert settings.get("font_size", 12) == 12
        with pytest.raises(OSError):
            settings.update({"tab_height": 30})
    assert settings.get("font_size", 12) == 20
    assert names(settings_file.parent) == ["settings.json"]


def test_broken_settings_are_set_aside(settings_file):
    settings_file.parent.mkdir()
    for content in ("{oops", "[]"):
        settings_file.write_text(content)
        assert settings.get("font_size", 12) == 12
        assert settings_file.with_name("settings.json.broken").read_text() == content
        assert not settings_file.exists()
