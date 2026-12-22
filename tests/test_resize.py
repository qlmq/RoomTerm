"""Drawing the terminal while its size changes."""

import json

from roomterm.appearance import Appearance
from roomterm.terminal_widget import TerminalView
from qt_wait import pause, wait_until

# Looks at what each frame with a new canvas size is going to show. Added after the
# observer in terminal.js, so it runs after that one, just before the frame is shown.
PROBE = """
window.frames = [];
const canvas = document.querySelector(".xterm-screen canvas:not(.xterm-link-layer)");
const copy = document.createElement("canvas");
copy.width = 300;
copy.height = 100;
const context = copy.getContext("2d", { willReadFrequently: true });
let width = canvas.width;
new ResizeObserver(() => {
  if (canvas.width === width) return;
  width = canvas.width;
  context.clearRect(0, 0, 300, 100);
  context.drawImage(canvas, 0, 0);
  const { data } = context.getImageData(0, 0, 300, 100);
  frames.push(data.some((value, index) => index % 4 === 1 && value > 120));
}).observe(document.getElementById("terminal"));
"""


def test_text_stays_visible_while_resizing():
    view = TerminalView(Appearance())
    ready = []
    view._host.ready_received.connect(lambda: ready.append(True))
    view.resize(800, 400)
    view.show()
    assert wait_until(lambda: ready)
    view._host.output.emit("some text\r\n" * 5)
    pause(300)
    view.page().runJavaScript(PROBE)
    for step in range(20):
        view.resize(800 + 15 * step, 400)
        pause(30)
    frames = []
    view.page().runJavaScript("JSON.stringify(frames)", 0, frames.append)
    assert wait_until(lambda: frames)
    frames = json.loads(frames[0])
    assert len(frames) > 5
    assert all(frames)
    view.close()
    view.deleteLater()
