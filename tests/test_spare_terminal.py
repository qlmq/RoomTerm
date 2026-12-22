"""The terminal loaded in advance for the next pane."""

import PySide6QtAds as ads
import pytest

from roomterm import settings
from roomterm.profiles import ProfileSet, ShellProfile
from roomterm.window_manager import WindowManager
from qt_wait import pause, wait_until

SHELL = ShellProfile("Shell", ["cmd.exe", "/q", "/k", "prompt $g"])


@pytest.fixture
def window():
    window = WindowManager(ProfileSet([SHELL], SHELL)).create_window()
    window.resize(1000, 600)
    window.show()
    window.add_pane(ads.CenterDockWidgetArea)
    assert wait_until(lambda: window.manager._spare and window.manager._spare._ready)
    yield window
    window.close()
    pause(200)


def evaluate(terminal, script):
    results = []
    terminal.page().runJavaScript(script, 0, results.append)
    assert wait_until(lambda: results)
    return results[0]


def screen(terminal):
    return evaluate(terminal, """(() => {
      const buffer = roomterm.term.buffer.active, lines = [];
      for (let i = 0; i < buffer.length; i++) lines.push(buffer.getLine(i).translateToString(true));
      return lines.join("\\n");
    })()""")


@pytest.mark.parametrize("area", [ads.CenterDockWidgetArea, ads.RightDockWidgetArea])
def test_shell_starts_in_the_size_of_its_pane(window, area):
    spare = window.manager._spare
    starts = []
    spare._host.start_received.connect(lambda *size: starts.append(size))
    assert window.add_pane(area).widget() is spare
    assert wait_until(lambda: starts)
    pause(300)
    size = evaluate(spare, "[roomterm.term.cols, roomterm.term.rows].join()")
    assert ",".join(map(str, starts[0])) == size
    assert len(starts) == 1
    assert wait_until(lambda: window.manager._spare and window.manager._spare is not spare)


def test_keys_typed_before_the_shell_runs_reach_it(window):
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    assert terminal.session.pid is None
    terminal._host.input("echo early%OS%\r")
    assert wait_until(lambda: "earlyWindows_NT" in screen(terminal))


def test_panes_opened_in_a_row_all_start(window):
    for _ in range(3):  # Only the first can use the spare one.
        window.add_pane(ads.RightDockWidgetArea)
    assert wait_until(lambda: all(t.session.pid for t in window.terminals()))
    assert len(set(window.terminals())) == 4


def test_spare_follows_the_color_scheme(window):
    settings.update({"color_scheme": "Nord"})
    window.manager.apply_settings()
    terminal = window.add_pane(ads.CenterDockWidgetArea).widget()
    background = "roomterm.term.options.theme.background"
    assert wait_until(lambda: evaluate(terminal, background) == "#2e3440", 3)
