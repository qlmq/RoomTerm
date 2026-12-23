from __future__ import annotations

import ctypes
import os
import subprocess
import sys

from roomterm import elevation
from roomterm.paths import DATA_DIR, SESSION_FILE
from roomterm.single_instance import SingleInstance

# How long one thread may keep the others waiting. The default of 5 ms lets drawing hold
# up the thread that reads the shell's output.
_SWITCH_INTERVAL_S = 0.0002


def configure_qt() -> None:
    """Process-wide Qt settings; call before creating the QApplication."""
    from PySide6.QtCore import QCoreApplication, Qt

    # Dragging a pane turns the dock area into a native window. By default its
    # siblings follow, and as a native window of its own the title bar would no
    # longer move the main window.
    QCoreApplication.setAttribute(
        Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings
    )


def main() -> int:
    # For a restart: Qt's setup changes the variables, and would again each time.
    environment = os.environ.copy()
    request = elevation.from_arguments(sys.argv[1:])
    is_elevated = elevation.is_elevated() or (
        # As the built-in administrator, whose programs all have the rights.
        elevation.is_admin() and request != elevation.Request()
    )
    instance = None if is_elevated else SingleInstance(DATA_DIR)
    if instance and not instance.claim():
        return 0
    sys.setswitchinterval(_SWITCH_INTERVAL_S)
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

    manager = WindowManager(profiles, None if is_elevated else SESSION_FILE, is_elevated)
    if is_elevated:
        if request.replaces and not elevation.take_over(request.replaces):
            return 0
        manager.reopen(request.windows)
        if manager.windows:
            manager.bring_to_front(manager.windows[-1])
        else:  # None requested, or only one without panes.
            manager.open_window(profiles.find(request.shell))
    elif not manager.restore():
        window = manager.create_window()
        window.add_pane(ads.CenterDockWidgetArea)
        window.add_pane(ads.RightDockWidgetArea)
        window.show()
    if instance:
        manager.last_window_closed.connect(instance.release)
        instance.listen(manager.open_window)
    exit_code = app.exec()
    if manager.restart_requested:
        # It keeps the administrator rights, but has no file with the windows then.
        again = elevation.Request(windows=manager.last_states if is_elevated else [])
        arguments = elevation.to_arguments(again)
        subprocess.Popen([sys.executable, "-m", "roomterm", *arguments], env=environment)
    return exit_code
