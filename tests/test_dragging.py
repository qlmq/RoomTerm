"""Dragging the rows of the tab list, and the list itself."""

import os
import subprocess
import sys
from pathlib import Path


def test_tab_list():
    """On its own, with a cursor that only Qt knows of: Windows has none where the windows of
    the tests are, and that of the user is not for tests."""
    folder = Path(__file__).parent
    fonts = Path(os.environ["WINDIR"], "Fonts")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "offscreen_dragging.py"],
        cwd=folder, capture_output=True, text=True, timeout=60,
        env=os.environ | {"QT_QPA_PLATFORM": "offscreen", "QT_QPA_FONTDIR": str(fonts)},
    )  # fmt: skip
    assert result.returncode == 0, result.stdout + result.stderr
