from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

# None of these may import Qt, which takes far longer than asking a RoomTerm already running.
from roomterm import elevation, error_log
from roomterm.open_request import parse
from roomterm.paths import DATA_DIR, ERROR_LOG_FILE, SESSION_FILE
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
    error_log.start(ERROR_LOG_FILE)
    for_admin = elevation.from_arguments(sys.argv[1:])
    request = parse(sys.argv[1:]) if for_admin == elevation.Request() else None
    # Not in the folder to open: Python and the search for a shell's program would also
    # look there, and it could not be deleted.
    os.chdir(Path(__file__).resolve().parents[1])
    is_elevated = elevation.is_elevated() or (
        # As the built-in administrator, whose programs all have the rights.
        elevation.is_admin() and for_admin != elevation.Request()
    )
    instance = None if is_elevated else SingleInstance(DATA_DIR)
    if instance and not instance.claim(request):
        return 0
    sys.setswitchinterval(_SWITCH_INTERVAL_S)
    configure_qt()

    import PySide6QtAds as ads
    from PySide6.QtWidgets import QApplication, QMessageBox

    from roomterm import environment, i18n, pasted_images, theme
    from roomterm.appearance import load_appearance
    from roomterm.i18n import tr
    from roomterm.profiles import load_profiles
    from roomterm.window_manager import WindowManager

    app = QApplication(sys.argv)
    app.setApplicationName("RoomTerm")
    # Without its own ID the taskbar shows the Python icon. Must match the ID in
    # tools/make_shortcut.ps1.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RoomTerm")
    theme.apply(app, load_appearance())
    if problem := i18n.load(i18n.saved_language()):
        error_log.write(f"translation not loaded: {problem}")
    try:
        profiles = load_profiles()
    except (OSError, ValueError, KeyError, TypeError) as error:
        message = tr("The profiles could not be loaded:\n{error}").format(error=error)
        QMessageBox.critical(None, "RoomTerm", message)
        return 1

    manager = WindowManager(profiles, None if is_elevated else SESSION_FILE, is_elevated)
    if is_elevated:
        if for_admin.replaces and not elevation.take_over(for_admin.replaces):
            return 0
        manager.reopen(for_admin.windows)
        if manager.windows:
            manager.bring_to_front(manager.windows[-1])
        elif request:
            manager.open_request(request)
        else:  # None requested, or only one without panes.
            manager.open_window(profiles.find(for_admin.shell))
    else:
        is_restored = manager.restore()
        if request:
            manager.open_request(request)
        elif not is_restored:
            window = manager.create_window()
            window.add_pane(ads.CenterDockWidgetArea)
            window.add_pane(ads.RightDockWidgetArea)
            window.show()
    pasted_images.remove_old()
    if instance:
        manager.last_window_closed.connect(instance.release)
        instance.listen(manager.open_request)
    exit_code = app.exec()
    if manager.restart_requested:
        # It keeps the administrator rights, but has no file with the windows then.
        again = elevation.Request(windows=manager.last_states if is_elevated else [])
        arguments = [sys.executable, "-m", "roomterm", *elevation.to_arguments(again)]
        subprocess.Popen(arguments, env=environment.for_programs())
    return exit_code
