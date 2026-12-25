"""Bringing back what was in the input box of Claude Code, with a stand-in for it that
draws the box in the same way."""

import json
import sys
import time
import uuid

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from roomterm import ghostty_vt as vt, settings
from roomterm.claude_input import Input, in_parts, read_input
from roomterm.session_store import load_session
from roomterm.settings_dialog import SettingsDialog
from common import TAB, shells_run
from qt_wait import pause, wait_until

COLS = 40
SESSION = str(uuid.uuid4())

# Shows a suggestion if told to, and otherwise what is typed. Notes all it is sent.
STAND_IN = """
import ctypes, json, os, pathlib, sys, time
folder = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
console = ctypes.WinDLL("kernel32")
console.GetStdHandle.restype = ctypes.c_void_p
keys, screen = (ctypes.c_void_p(console.GetStdHandle(n)) for n in (-10, -11))
console.SetConsoleMode(keys, 0x200)  # Every key at once, as terminals send them.
console.SetConsoleMode(screen, 0x7)
def read():
    buffer, count = ctypes.create_unicode_buffer(4096), ctypes.c_ulong()
    console.ReadConsoleW(keys, buffer, 4096, ctypes.byref(count), None)
    return buffer[: count.value]
def tell(status):
    data = {"kind": "interactive", "cwd": os.getcwd(), "status": status, "sessionId": "SESSION"}
    new = folder / f"{os.getpid()}.new"
    new.write_text(json.dumps(data))
    while True:
        try:
            new.replace(folder / "sessions" / f"{os.getpid()}.json")
            break
        except PermissionError:  # Just being read.
            time.sleep(0.01)
def draw(text):
    rule = "─" * os.get_terminal_size().columns
    box = f"{rule}\\r\\n❯\\xa0{text}\\r\\n{rule}\\r\\n  status\\x1b[2;3H"
    print(f"\\x1b[?2026h\\x1b[H\\x1b[2J{box}\\x1b[?2026l", end="", flush=True)
tell("idle")
suggestion = folder / "suggestion"
draw("\\x1b[2m" + suggestion.read_text("utf-8") + "\\x1b[m" if suggestion.exists() else "")
print("\\x1b[?2004h", end="", flush=True)
typed = ""
while data := read():
    with (folder / "sent").open("a", encoding="utf-8", newline="") as sent:
        sent.write(data)
    if data == "B":
        tell("busy")
        continue
    typed += data.replace("\\x1b[200~", "").replace("\\x1b[201~", "")
    draw(typed.replace("\\r", "\\n").replace("\\n", "\\r\\n  "))
""".replace("SESSION", SESSION)


def shown(text, cols=COLS, more="", prompt="❯"):
    """What is read of a screen with this in the box."""
    terminal = vt.Terminal(cols, 24, lambda _: None, lambda _: None)
    rule = "─" * cols
    box = f"{rule}\r\n{prompt}\xa0{text}\r\n───{more}{rule[len(more) + 3:]}"
    terminal.write(f"❯ earlier\r\n\r\n{box}\r\n  status\x1b[4;3H".encode())
    _, rows = terminal.read_frame(all_rows=True)
    result = read_input([rows[y] for y in sorted(rows)], cols)
    terminal.close()
    return result


def test_what_is_read_of_the_box():
    assert shown("") == Input("")
    assert shown("some text 日本語 too") == Input("some text 日本語 too")
    assert shown("\x1b[2mテストも書いて\x1b[m") == Input("テストも書いて", True)
    # Typed over a suggestion, or with a part that looks like one.
    assert shown("a \x1b[2mb\x1b[m") == Input("a b")
    # As Claude Code draws it in cmd and PowerShell.
    assert shown("some text\r\n  日本語", prompt=">") == Input("some text\n日本語")
    assert shown("\x1b[2mテストも書いて\x1b[m", prompt=">") == Input("テストも書いて", True)
    assert shown("", prompt=">") == Input("") and shown("text", prompt="!") is None
    # With the cursor drawn by Claude Code, over the first character or after the text.
    assert shown("\x1b[7mテ\x1b[27;2mストも書いて\x1b[m") == Input("テストも書いて", True)
    assert shown("\x1b[7mT\x1b[27;2mry it\x1b[m") == Input("Try it", True)
    assert shown("\x1b[7ma\x1b[27mb c") == Input("ab c")
    assert shown("a\x1b[7mb\x1b[27;2mc\x1b[m") == Input("abc")
    assert shown("a\x1b[7m \x1b[m") == Input("a") and shown("\x1b[7m \x1b[m") == Input("")
    # The indent is that of the box; what the user indented and left empty stays.
    assert shown("a\r\n\r\n    b") == Input("a\n\n  b")
    # Not all of it is on the screen.
    assert shown("see [Pasted text #1 +13 lines]") is None
    assert shown("a\r\n  b", more=" ↓ 3 more ") is None


def test_wrapped_lines_are_joined():
    # As Claude Code wraps them: the text has 36 of the 40 columns.
    assert shown("The quick brown fox jumps over the\r\n  lazy dog").text == (
        "The quick brown fox jumps over the lazy dog"
    )
    word = "x" * 50
    assert shown(f"{word[:36]}\r\n  {word[36:]} y").text == f"{word} y"
    assert shown(f"{'長' * 18}\r\n  い文").text == "長" * 18 + "い文"
    assert shown("日本語のEnglish\r\n  " + "長い" * 8).text == "日本語のEnglish " + "長い" * 8
    assert shown("short\r\n  line").text == "short\nline"


def test_parts_of_a_draft():
    text = "a\n\n" + "b" * 700 + "\nc"
    assert "".join(in_parts(text)) == text
    assert max(map(len, in_parts(text))) <= 300 and in_parts(text)[:2] == ["a\n", "\n"]


@pytest.mark.parametrize("screen", ["", "$ ls", "❯\xa0text", "───\r\n text\r\n───", "───\r\n───"])
def test_screens_without_a_box(screen):
    terminal = vt.Terminal(COLS, 24, lambda _: None, lambda _: None)
    terminal.write(screen.encode())
    _, rows = terminal.read_frame(all_rows=True)
    assert read_input([rows[y] for y in sorted(rows)], COLS) is None
    terminal.close()


@pytest.fixture
def claude(tmp_path, monkeypatch, request):
    folder, programs = tmp_path / "claude", tmp_path / "bin"
    for name in ("sessions", "projects/some-project"):
        (folder / name).mkdir(parents=True)
    (folder / "projects" / "some-project" / f"{SESSION}.jsonl").touch()
    programs.mkdir()
    script = programs / "stand_in.py"
    script.write_text(STAND_IN.replace("❯", getattr(request, "param", ">")), encoding="utf-8")
    (programs / "claude.cmd").write_text(f'@"{sys.executable}" "{script}"\n')
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PATH", str(programs), prepend=";")
    settings.update({settings.RESTORE_CLAUDE_INPUT: True})
    return folder


def sent(folder):
    path = folder / "sent"
    return path.read_bytes().decode() if path.exists() else ""


def begin(start):
    manager = start()
    manager._claude_timer.setInterval(50)
    window = manager.create_window()
    window.show()
    terminal = window.add_pane(TAB).widget()
    assert wait_until(lambda: shells_run(window))
    terminal.session.write("claude\r")
    assert wait_until(lambda: terminal.claude_status == "idle" and box(terminal))
    return manager, terminal


def box(terminal):
    return read_input(terminal.read_rows(), terminal.terminal.cols)


def restart(start, manager, tmp_path):
    """Returns the new manager's terminal, with the box shown, and the saved pane."""
    manager.quit(restart=True)
    (saved,), = (window.panes for window in load_session(tmp_path / "session.json"))
    manager = start(restore=True)
    manager._claude_timer.setInterval(50)
    terminal, = manager.windows[0].terminals()
    assert wait_until(lambda: terminal.claude_status == "idle" and box(terminal))
    return manager, terminal, saved


@pytest.mark.parametrize("claude", ["❯", ">"], indirect=True)
def test_draft_comes_back_without_being_sent(start, claude, tmp_path):
    manager, terminal = begin(start)
    terminal.session.write("\x1b[200~書きかけ draft\nsecond\x1b[201~")
    assert wait_until(lambda: box(terminal) == Input("書きかけ draft\nsecond"))
    (claude / "sent").unlink()
    manager, terminal, saved = restart(start, manager, tmp_path)
    assert (saved.draft, saved.suggestion) == ("書きかけ draft\nsecond", None)
    assert wait_until(lambda: box(terminal) == Input("書きかけ draft\nsecond"))
    # Line by line, and no line break outside of a paste, where it would send the text.
    assert sent(claude) == "\x1b[200~書きかけ draft\n\x1b[201~\x1b[200~second\x1b[201~"


@pytest.mark.parametrize("claude", ["❯", ">"], indirect=True)
def test_suggestion_is_shown_until_accepted(start, claude, tmp_path):
    (claude / "suggestion").write_text("テストも書いて ok", "utf-8")
    manager, terminal = begin(start)
    assert box(terminal) == Input("テストも書いて ok", True)
    (claude / "suggestion").unlink()
    manager, terminal, saved = restart(start, manager, tmp_path)
    assert (saved.draft, saved.suggestion) == (None, "テストも書いて ok")
    assert wait_until(lambda: terminal._hint())
    # Only shown, and still known at the next restart.
    assert box(terminal) == Input("") and sent(claude) == ""
    manager, terminal, saved = restart(start, manager, tmp_path)
    assert saved.suggestion == "テストも書いて ok"
    assert wait_until(lambda: terminal._hint())
    # Typing hides it.
    QTest.keyClick(terminal, Qt.Key.Key_X)
    assert wait_until(lambda: box(terminal) == Input("x") and not terminal._hint())
    QTest.keyClick(terminal, Qt.Key.Key_Tab)  # For Claude Code.
    assert wait_until(lambda: sent(claude) == "x\t")


@pytest.mark.parametrize("key", [Qt.Key.Key_Tab, Qt.Key.Key_Right])
def test_accepting_a_suggestion(start, claude, tmp_path, key):
    (claude / "suggestion").write_text("テストも書いて", "utf-8")
    manager, terminal = begin(start)
    (claude / "suggestion").unlink()
    manager, terminal, _ = restart(start, manager, tmp_path)
    assert wait_until(lambda: terminal._hint())
    QTest.keyClick(terminal, key)
    assert wait_until(lambda: box(terminal) == Input("テストも書いて"))
    assert sent(claude) == "\x1b[200~テストも書いて\x1b[201~"


def test_suggestion_ends_with_the_next_turn(start, claude, tmp_path):
    (claude / "suggestion").write_text("old")
    manager, terminal = begin(start)
    (claude / "suggestion").unlink()
    manager, terminal, _ = restart(start, manager, tmp_path)
    assert wait_until(lambda: terminal._hint())
    terminal.session.write("B")
    assert wait_until(lambda: terminal.claude_status == "busy")
    assert not terminal._hint() and terminal.claude_input(True) == (None, None)


def test_suggestion_is_saved_right_after_the_turn(start, claude, tmp_path):
    (claude / "suggestion").write_text("next")
    manager, terminal = begin(start)
    manager._claude_timer.stop()
    terminal.set_claude_status("busy")  # As last seen, up to a second ago.
    assert manager.states()[0].panes[0].suggestion == "next"
    # While Claude Code works, it shows other things in the box.
    file, = (claude / "sessions").glob("*.json")
    file.write_text(json.dumps(json.loads(file.read_text()) | {"status": "busy"}))
    assert manager.states()[0].panes[0].suggestion is None


def test_nothing_is_saved_unless_wanted(start, claude, tmp_path):
    settings.update({settings.RESTORE_CLAUDE_INPUT: False})
    manager, terminal = begin(start)
    terminal.session.write("secret")
    assert wait_until(lambda: box(terminal) == Input("secret"))
    manager.autosave()
    data = (tmp_path / "session.json").read_text("utf-8")
    assert "secret" not in data and json.loads(data)["windows"][0]["panes"][0]["draft"] is None
    pause(10)


def test_restarting_again_before_the_draft_is_shown(start, claude, tmp_path):
    manager, terminal = begin(start)
    terminal._sent_draft, terminal._sent_at = "draft", time.monotonic()
    assert terminal.claude_input(True) == ("draft", None)
    terminal._sent_at -= 20  # Shown, and deleted by the user.
    assert terminal.claude_input(True) == (None, None)


def test_drawing_a_suggestion(window):
    terminal = window.add_pane(TAB).widget()
    assert wait_until(lambda: shells_run(window))
    rule = "─" * terminal.terminal.cols
    terminal.feed(f"\x1b[H\x1b[2J{rule}\r\n❯\xa0\r\n{rule}\x1b[2;3H\x1b[?25l")
    terminal.read_rows()

    def picture():
        """The row of the box."""
        ratio, height = terminal.devicePixelRatioF(), terminal._cell_height
        image = terminal.grab().toImage()
        return image.copy(0, round(8 * ratio) + height, image.width() - round(20 * ratio), height)

    empty = picture()
    terminal._suggestion = "write 日本\n語"
    y, hint = terminal._hint()
    assert (y, hint.start, hint.end, hint.text.split()) == (1, 2, 15, ["write"])
    assert [column for column, *_ in hint.others] == [8, 10, 13]
    drawn = picture()
    assert drawn != empty
    QTest.keyClick(terminal, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert terminal._hint()  # That key is for Claude Code.
    # As if Claude Code had suggested it.
    terminal._suggestion = ""
    terminal.feed("\x1b[2mwrite 日本 語\x1b[m\x1b[2;3H")
    terminal.read_rows()
    assert picture() == drawn

    # When it draws the cursor itself, that of the terminal is hidden and elsewhere.
    terminal.feed("\x1b[2;1H\x1b[2K❯\xa0\x1b[7m \x1b[m\x1b[5;9H")
    terminal.read_rows()
    terminal._suggestion = "write 日本\n語"
    own = picture()
    assert own not in (empty, drawn)
    terminal._suggestion = ""
    terminal.feed("\x1b[2;3H\x1b[7mw\x1b[27;2mrite 日本 語\x1b[m\x1b[5;9H")
    terminal.read_rows()
    # The letter under the cursor may reach a bit into the next cell.
    end = round(10 * terminal.devicePixelRatioF()) + 3 * terminal._cell_width
    for part in (0, 0, end, own.height()), (end + 2, 0, own.width(), own.height()):
        assert picture().copy(*part) == own.copy(*part)


def test_only_as_much_of_a_suggestion_as_fits(window):
    terminal = window.add_pane(TAB).widget()
    cols = terminal.terminal.cols
    terminal.feed(f"\x1b[H\x1b[2J{'─' * cols}\r\n❯\xa0\r\n{'─' * cols}\x1b[2;3H")
    terminal.read_rows()
    terminal._suggestion = "長" * cols
    assert cols - 1 <= terminal._hint()[1].end <= cols


def test_reading_while_scrolled_up(window):
    terminal = window.add_pane(TAB).widget()
    assert wait_until(lambda: shells_run(window))
    rule = "─" * terminal.terminal.cols
    terminal.feed("line\r\n" * 100 + f"{rule}\r\n❯\xa0draft\r\n{rule}\r\n")
    terminal.read_rows()
    terminal.terminal.scroll_to(3)
    assert terminal.claude_input(True) == ("draft", None)
    assert terminal.terminal.scrollbar()[1] == 3  # Still there.
    assert terminal._rows[0].runs[0].text == "line"


def test_choosing_it_in_the_settings(window):
    before = False  # Unless the user wants it.
    for is_wanted in (True, False):
        dialog = SettingsDialog(window, window.manager.profiles)
        choice = dialog.pages[0].claude_input
        assert choice.isChecked() is before
        choice.setChecked(is_wanted)
        dialog.accept()
        assert settings.get(settings.RESTORE_CLAUDE_INPUT, not is_wanted) is is_wanted
        before = is_wanted
