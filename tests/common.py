"""What the tests with windows have in common."""

import PySide6QtAds as ads
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QApplication

from roomterm.profiles import ProfileSet, ShellProfile
from qt_wait import pause, wait_until

TAB, RIGHT, BELOW = (
    ads.CenterDockWidgetArea, ads.RightDockWidgetArea, ads.BottomDockWidgetArea,
)  # fmt: skip

# The one that starts fastest.
SHELL = ShellProfile("Shell", ["cmd.exe"])
OTHER = ShellProfile("Other", ["cmd.exe"])
PROFILES = ProfileSet([SHELL, OTHER], SHELL)


def docks(window):
    return list(window.dock_manager.dockWidgetsMap().values())


def titles(window):
    return [dock.windowTitle() for dock in docks(window)]


def pane(window, name):
    """The pane with this number or title."""
    if isinstance(name, int):
        return window.dock_manager.findDockWidget(f"pane-{name}")
    return next(dock for dock in docks(window) if dock.windowTitle() == name)


def focus(window, dock):
    pause(0)  # A window just restored gives it to the pane used last.
    dock.setAsCurrentTab()
    window._activate_pane(dock)
    assert wait_until(lambda: window.focused_pane() is dock and dock.widget().hasFocus())


def actions(menu):
    """What a menu offers."""
    return {action.text(): action for action in menu.actions() if action.isVisible()}


def pixel(widget, x, y):
    return widget.grab().toImage().pixelColor(QPoint(x, y)).name()


def shells_run(window):
    return all(terminal.session.pid for terminal in window.terminals())


def in_dialog(choose):
    """Have `choose` called with the next modal dialog, once it is shown."""
    def look():
        dialog = QApplication.activeModalWidget()
        choose(dialog) if dialog and dialog.isVisible() else QTimer.singleShot(10, look)

    QTimer.singleShot(0, look)
