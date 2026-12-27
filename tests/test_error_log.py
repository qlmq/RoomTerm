"""The record of unexpected errors. In processes of their own, since it is for all of one."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = str(Path(__file__).parents[1] / "src")
START = f"""
import sys, threading
sys.path.insert(0, {SOURCE!r})
from pathlib import Path
from roomterm import error_log
error_log.start(Path(sys.argv[1]))
"""
TIME = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d"


@pytest.fixture
def log(tmp_path):
    return tmp_path / "data" / "errors.log"


def run(log, script, program="python.exe"):
    program = Path(sys.executable).with_name(program)
    return subprocess.run(
        [program, "-c", START + script, log], capture_output=True, text=True, timeout=30
    )


@pytest.mark.parametrize("program", ["python.exe", "pythonw.exe"])
def test_what_is_written(log, program):
    result = run(log, """
def fail(text):
    raise ValueError(text)

class Unlucky:
    def __del__(self):
        fail("while deleting")

error_log.write("not saved: 日本語")
thread = threading.Thread(target=fail, args=("in a thread",), name="reader")
thread.start()
thread.join()
Unlucky()
from PySide6.QtCore import QCoreApplication, QTimer
app = QCoreApplication([])
QTimer.singleShot(0, lambda: fail("in a slot"))
QTimer.singleShot(1, app.quit)
app.exec()
fail("at the end")
""", program)
    assert result.returncode == 1
    entries = log.read_text("utf-8").split("\n\n")
    assert entries.pop() == ""
    assert all(re.match(TIME + "\n", entry) for entry in entries)
    message, *errors = entries
    assert message.endswith("\nnot saved: 日本語")
    ends = ("in a thread", "while deleting", "in a slot", "at the end")
    assert [entry.splitlines()[-1] for entry in errors] == [f"ValueError: {end}" for end in ends]
    assert "In thread reader:" in errors[0] and "Unlucky.__del__" in errors[1]
    if program == "python.exe":  # The console shows them as before.
        assert all(f"ValueError: {end}" in result.stderr for end in ends)


def test_errors_that_come_again_and_again(log):
    run(log, """
def fail(n):
    raise ValueError(n)

for n in range(1, 151):
    try:
        fail(n)
    except ValueError as error:
        sys.excepthook(type(error), error, error.__traceback__)
error_log.write("something else")
""")
    text = log.read_text("utf-8")
    assert re.findall(r"ValueError: (\d+)", text) == ["1", "10", "100"]
    assert re.findall(r", (\d+) times", text) == ["10", "100"] and "something else" in text


def test_crash_outside_of_python(log):
    crash = "import faulthandler\ndef read_nothing():\n    faulthandler._sigsegv()\nread_nothing()"
    assert run(log, crash).returncode
    assert "Segmentation fault" in log.read_text("utf-8")
    for _ in range(2):  # The time is added once.
        run(log, "")
        found = log.read_text("utf-8")
        assert re.search(rf"in read_nothing\n(.*\n)*\(The above is from {TIME}\.\)\n\n$", found)
        assert found.count("The above") == 1


def test_large_file_is_replaced(log):
    log.parent.mkdir()
    log.write_text("x" * 1_000_001 + "\n\n")
    run(log, "error_log.write('new')")
    assert log.read_text().endswith("\nnew\n\n") and log.stat().st_size < 100
    assert log.with_name("errors.old.log").stat().st_size > 1_000_000


def test_without_a_file(log):
    log.mkdir(parents=True)  # Cannot be opened.
    result = run(log, "error_log.write('goes on')")
    assert result.returncode == 0 and "goes on" in result.stderr


def test_nothing_is_written_without_errors_or_when_interrupted(log):
    run(log, "raise KeyboardInterrupt")
    assert log.read_text() == ""
