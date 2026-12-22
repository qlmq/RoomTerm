from __future__ import annotations

import ctypes
import os
import subprocess
import sys

from roomterm.paths import DATA_DIR, SESSION_FILE
from roomterm.single_instance import SingleInstance

# Chromium slows timers in hidden pages, which would stall programs whose
# output goes to a background tab. Must be set before WebEngine starts.
_CHROMIUM_FLAGS = "--disable-background-timer-throttling --disable-renderer-backgrounding"


def configure_qt() -> None:
    """Process-wide Qt settings; call before creating the QApplication."""
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(
        filter(None, (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS"), _CHROMIUM_FLAGS))
    )

    from PySide6.QtCore import QCoreApplication, Qt

    # Qt would otherwise create a shader cache folder under %LOCALAPPDATA%.
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DisableShaderDiskCache)
    # Dragging a pane turns the dock area into a native window. By default its
    # siblings follow, and as a native window of its own the title bar would no
    # longer move the main window.
    QCoreApplication.setAttribute(
        Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings
    )


def main() -> int:
    # For a restart: Qt's setup changes the variables, and would again each time.
    environment = os.environ.copy()
    instance = SingleInstance(DATA_DIR)
    if not instance.claim():
        return 0
    configure_qt()

    import PySide6QtAds as ads
    from PySide6.QtWidgets import QApplication, QMessageBox

    from roomterm import i18n, theme
    from roomterm.appearance import load_appearance
    from roomterm.i18n import tr
    from roomterm.profiles import load_profiles
    from roomterm.window_manager import WindowManager

    app = QApplication(sys.argv)
    app.setApplicationName("RoomTerm")
    # Without its own ID the taskbar shows the Python icon. Must match the ID in
    # tools/make_shortcut.ps1.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RoomTerm")
    theme.apply(app, load_appearance().color_scheme)
    if problem := i18n.load(i18n.saved_language()):
        print(f"translation not loaded: {problem}", file=sys.stderr)
    try:
        profiles = load_profiles()
    except (OSError, ValueError, KeyError, TypeError) as error:
        QMessageBox.critical(None, "RoomTerm", tr("The profiles could not be loaded:\n{error}").format(error=error))
        return 1

    manager = WindowManager(profiles, SESSION_FILE)
    if not manager.restore():
        window = manager.create_window()
        window.add_pane(ads.CenterDockWidgetArea)
        window.add_pane(ads.RightDockWidgetArea)
        window.show()
    manager.last_window_closed.connect(instance.release)
    instance.listen(manager.open_window)
    exit_code = app.exec()
    if manager.restart_requested:
        subprocess.Popen([sys.executable, "-m", "roomterm"], env=environment)
    return exit_code
