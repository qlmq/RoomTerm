"""What the tests with windows have in common."""

import nt
import sys

import PySide6QtAds as ads
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QFontInfo
from PySide6.QtWidgets import QApplication, QToolButton

from roomterm.main_window import MainWindow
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
    return window._docks()


def group(dock):
    """The panes whose tabs are together with this one. Not from the library: see
    MainWindow._docks."""
    windows = (w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow))
    (window,) = (w for w in windows if dock in docks(w))
    return window._docks_in(dock.dockAreaWidget())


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


def in_use(window):
    """The title of the pane that gets what is typed, if RoomTerm knows of it."""
    dock = window.focused_pane()
    return dock.windowTitle() if dock and dock.widget().hasFocus() else None


def actions(menu):
    """What a menu offers."""
    return {action.text(): action for action in menu.actions() if action.isVisible()}


def toolbar_items(window):
    """The buttons by the name in their tooltip, and the gaps as in the settings."""
    def name(item):
        is_button = isinstance(item, QToolButton)
        return item.toolTip().splitlines()[0].partition(" (")[0] if is_button else item.objectName()

    return {name(item): item for item in window.title_bar.toolbar.items}


def pixel(widget, x, y):
    return widget.grab().toImage().pixelColor(QPoint(x, y)).name()


def shown_font(widget):
    """What the widget is really shown in."""
    widget.ensurePolished()
    font = QFontInfo(widget.font())
    return font.family(), round(font.pointSizeF())


def install_claude(stand_in, tmp_path, monkeypatch):
    """Have the shells start this script as `claude`. Returns its folder for the sessions."""
    folder, programs = tmp_path / "claude", tmp_path / "bin"
    for name in ("sessions", "projects/some-project"):
        (folder / name).mkdir(parents=True)
    programs.mkdir()
    script = programs / "stand_in.py"
    script.write_text(stand_in, encoding="utf-8")
    (programs / "claude.cmd").write_text(f'@"{sys.executable}" "{script}" %*\n')
    path = next(name for name in nt.environ if name.upper() == "PATH")
    monkeypatch.setitem(nt.environ, path, f"{programs};{nt.environ[path]}")
    monkeypatch.setitem(nt.environ, "CLAUDE_CONFIG_DIR", str(folder))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))  # For RoomTerm itself.
    return folder


def shells_run(window):
    return all(terminal.session.pid for terminal in window.terminals())


def in_dialog(choose):
    """Have `choose` called with the next modal dialog, once it is shown."""
    def look():
        dialog = QApplication.activeModalWidget()
        choose(dialog) if dialog and dialog.isVisible() else QTimer.singleShot(10, look)

    QTimer.singleShot(0, look)
