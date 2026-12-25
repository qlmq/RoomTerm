"""Lets a window draw its own title bar while Windows keeps managing the frame.

Only the caption is removed. The sizing borders, shadow, rounded corners,
snapping, and the system menu stay native, as in Windows Terminal.
"""

from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes

from PySide6.QtCore import QByteArray, QEvent, QPoint
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QMainWindow, QWidget

from roomterm.title_bar import TitleBar

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCMOUSELEAVE = 0x02A2
HTCLIENT = 1
HTCAPTION = 2
HTMAXBUTTON = 9
HTTOP = 12
SM_CYSIZEFRAME = 33
SM_CXPADDEDBORDER = 92
SWP_FRAMECHANGED_ONLY = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35


class _WindowPlacement(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    ]


_user32 = ctypes.WinDLL("user32")
_user32.DefWindowProcW.argtypes = (
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
)  # fmt: skip
_user32.DefWindowProcW.restype = ctypes.c_ssize_t
_user32.SetWindowPos.argtypes = (
    wintypes.HWND, wintypes.HWND, *(ctypes.c_int,) * 4, wintypes.UINT,
)  # fmt: skip
_user32.GetActiveWindow.restype = wintypes.HWND
_user32.IsZoomed.argtypes = (wintypes.HWND,)
_user32.GetWindowPlacement.argtypes = (wintypes.HWND, ctypes.POINTER(_WindowPlacement))
_user32.GetDpiForWindow.argtypes = (wintypes.HWND,)
_user32.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
_dwmapi = ctypes.WinDLL("dwmapi")
_dwmapi.DwmSetWindowAttribute.argtypes = (
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
)  # fmt: skip


def is_active_but_hidden(window: QWidget) -> bool:
    """Whether Windows still sends the keys there. Qt hides a window without choosing another
    one, and knows of no active one then. False while another program has the keys."""
    return window.isHidden() and _user32.GetActiveWindow() == int(window.winId())


def set_caption_color(hwnd: int, color: str) -> None:
    """Color a native title bar (Windows 11; ignored on Windows 10)."""
    red, green, blue = bytes.fromhex(color.removeprefix("#"))
    # Its text and buttons are light or dark. Qt chooses that for all windows alike.
    is_dark = QColor(color).lightnessF() < 0.5
    for attribute, number in (
        (DWMWA_USE_IMMERSIVE_DARK_MODE, is_dark),
        (DWMWA_CAPTION_COLOR, red | green << 8 | blue << 16),
    ):
        value = wintypes.DWORD(number)
        _dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), 4)


def _frame_thickness(hwnd: int) -> int:
    dpi = _user32.GetDpiForWindow(hwnd)
    return sum(
        _user32.GetSystemMetricsForDpi(metric, dpi)
        for metric in (SM_CYSIZEFRAME, SM_CXPADDEDBORDER)
    )


class CustomTitleBarWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.title_bar = TitleBar(self)
        self.setMenuWidget(self.title_bar)
        # Recompute the frame now that nativeEvent() is in place.
        _user32.SetWindowPos(int(self.winId()), None, 0, 0, 0, 0, SWP_FRAMECHANGED_ONLY)

    def saveGeometry(self) -> QByteArray:
        """With the right normal size of a maximized window. Qt takes a frame off its top,
        which is there only while it is maximized (`_remove_caption`). So the window would
        get smaller each time it is restored."""
        data = bytearray(super().saveGeometry().data())
        normal = self.normalGeometry()
        # The format is Qt's own: nothing is changed if that is not where it was found.
        if self.isMaximized() and struct.unpack_from(">4i", data, 24) == normal.getCoords():
            struct.pack_into(">i", data, 28, normal.bottom() + 1 - self._normal_height())
        return QByteArray(bytes(data))

    def _normal_height(self) -> int:
        window = int(self.winId())
        placement = _WindowPlacement(length=ctypes.sizeof(_WindowPlacement))
        _user32.GetWindowPlacement(window, ctypes.byref(placement))
        rect = placement.rcNormalPosition
        height = rect.bottom - rect.top - _frame_thickness(window)  # At the bottom only.
        return round(height / self.devicePixelRatioF())

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self.title_bar.update_maximize_icon()
        super().changeEvent(event)

    def nativeEvent(self, _event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        kind = msg.message
        if kind == WM_NCCALCSIZE and msg.wParam:
            return True, self._remove_caption(msg)
        if kind == WM_NCHITTEST:
            hit = self._hit_test(msg)
            return (True, hit) if hit is not None else (False, 0)
        if kind == WM_NCMOUSEMOVE:
            self.title_bar.set_maximize_hovered(msg.wParam == HTMAXBUTTON)
        elif kind == WM_NCMOUSELEAVE:
            self.title_bar.set_maximize_hovered(False)
        elif msg.wParam == HTMAXBUTTON:
            # Windows would draw its own old-style button on these.
            if kind in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK):
                return True, 0
            if kind == WM_NCLBUTTONUP:
                self.title_bar.toggle_maximized()
                return True, 0
        return False, 0

    @staticmethod
    def _remove_caption(msg: wintypes.MSG) -> int:
        # lParam points to NCCALCSIZE_PARAMS, whose first member is the window
        # rectangle on entry and the client rectangle on return.
        rect = wintypes.RECT.from_address(msg.lParam)
        top = rect.top
        result = _user32.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, msg.lParam)
        # A maximized window extends past the screen edge by its frame.
        rect.top = top + (_frame_thickness(msg.hWnd) if _user32.IsZoomed(msg.hWnd) else 0)
        return result

    def _hit_test(self, msg: wintypes.MSG) -> int | None:
        """Classify a point in the title bar; None leaves it to the default."""
        point = wintypes.POINT(
            ctypes.c_short(msg.lParam & 0xFFFF).value,
            ctypes.c_short(msg.lParam >> 16 & 0xFFFF).value,
        )
        _user32.ScreenToClient(msg.hWnd, ctypes.byref(point))
        scale = self.devicePixelRatioF()
        position = QPoint(int(point.x / scale), int(point.y / scale))
        if not self.title_bar.rect().contains(position):
            return None
        if not _user32.IsZoomed(msg.hWnd) and point.y < _frame_thickness(msg.hWnd) // 2:
            return HTTOP
        if self.title_bar.is_maximize_button_at(position):
            return HTMAXBUTTON
        return HTCAPTION if self.title_bar.is_draggable_at(position) else HTCLIENT
