import time

from PySide6.QtCore import QEventLoop, QTimer


def pause(ms: int) -> None:
    # Not QTest.qWait: it holds the GIL and starves the reader thread.
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_until(condition, seconds: float = 15) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        pause(20)
    return False
