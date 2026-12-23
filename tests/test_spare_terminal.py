"""The terminal loaded in advance for the next pane."""

import pytest

from roomterm import settings
from common import RIGHT, TAB, pixel, shells_run
from qt_wait import pause, wait_until


@pytest.fixture
def window(window):
    window.manager._spare_timer.setInterval(0)
    window.add_pane(TAB)
    assert wait_until(lambda: window.manager._spare)
    return window


@pytest.mark.parametrize("area", [TAB, RIGHT])
def test_shell_starts_in_the_size_of_its_pane(window, area):
    spare = window.manager._spare
    assert window.add_pane(area).widget() is spare
    starts, resizes = [], []
    start = spare.session.start
    spare.session.start = lambda *size: (starts.append(size), start(*size))
    assert wait_until(lambda: starts)
    spare.resized.connect(lambda *size: resizes.append(size))
    pause(200)
    assert starts == [(spare.terminal.cols, spare.terminal.rows)] == [spare.grid_size()]
    assert not resizes
    assert wait_until(lambda: window.manager._spare and window.manager._spare is not spare)


def test_a_new_pane_gets_a_fair_part_of_the_space(window):
    first = window.terminals()[0]
    second = window.add_pane(RIGHT).widget()
    assert wait_until(lambda: second.session.pid)
    assert second.width() > first.width() * 0.6


def test_keys_typed_before_the_shell_runs_reach_it(window):
    terminal = window.add_pane(TAB).widget()
    assert terminal.session.pid is None
    terminal.typed.emit("echo early%OS%\r")
    assert wait_until(lambda: "earlyWindows_NT" in terminal.terminal.text())


def test_panes_opened_in_a_row_all_start(window):
    for _ in range(3):  # Only the first can use the spare one.
        window.add_pane(RIGHT)
    assert wait_until(lambda: shells_run(window))
    assert len(set(window.terminals())) == 4


def test_spare_follows_the_color_scheme(window):
    settings.update({"color_scheme": "Nord"})
    window.manager.apply_settings()
    terminal = window.add_pane(TAB).widget()
    assert wait_until(lambda: pixel(terminal, 1, 1) == "#2e3440", 3)
