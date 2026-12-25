"""Minimal binding to the Windows pseudo console (ConPTY) API.

https://learn.microsoft.com/windows/console/creating-a-pseudoconsole-session
Calls that block release the GIL, so each can have a thread of its own.
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

_READ_SIZE = 64 * 1024
_STARTF_USESTDHANDLES = 0x0100
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
_INFINITE = 0xFFFFFFFF
_WAIT_OBJECT_0 = 0


class _COORD(ctypes.Structure):
    _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
        ("lpAttributeList", ctypes.c_void_p),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def _declare(name: str, restype, *argtypes) -> None:
    function = getattr(_kernel32, name)
    function.restype, function.argtypes = restype, argtypes


_P = ctypes.POINTER
_declare("CreatePipe", wintypes.BOOL, _P(wintypes.HANDLE), _P(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD)
_declare("CreatePseudoConsole", ctypes.c_long, _COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, _P(ctypes.c_void_p))
_declare("ResizePseudoConsole", ctypes.c_long, ctypes.c_void_p, _COORD)
_declare("ClosePseudoConsole", None, ctypes.c_void_p)
_declare("InitializeProcThreadAttributeList", wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, _P(ctypes.c_size_t))
_declare("UpdateProcThreadAttribute", wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p)
_declare("DeleteProcThreadAttributeList", None, ctypes.c_void_p)
_declare("CreateProcessW", wintypes.BOOL, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, _P(_STARTUPINFOEXW), _P(_PROCESS_INFORMATION))
_declare("ReadFile", wintypes.BOOL, wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, _P(wintypes.DWORD), ctypes.c_void_p)
_declare("WriteFile", wintypes.BOOL, wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD, _P(wintypes.DWORD), ctypes.c_void_p)
_declare("CreateEventW", wintypes.HANDLE, ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
_declare("SetEvent", wintypes.BOOL, wintypes.HANDLE)
_declare("WaitForSingleObject", wintypes.DWORD, wintypes.HANDLE, wintypes.DWORD)
_declare("WaitForMultipleObjects", wintypes.DWORD, wintypes.DWORD, _P(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD)
_declare("GetExitCodeProcess", wintypes.BOOL, wintypes.HANDLE, _P(wintypes.DWORD))
_declare("TerminateProcess", wintypes.BOOL, wintypes.HANDLE, wintypes.UINT)
_declare("CloseHandle", wintypes.BOOL, wintypes.HANDLE)
_declare("SetConsoleCtrlHandler", wintypes.BOOL, ctypes.c_void_p, wintypes.BOOL)


def _check(succeeded: int) -> None:
    if not succeeded:
        raise ctypes.WinError(ctypes.get_last_error())


def _pipe() -> tuple[wintypes.HANDLE, wintypes.HANDLE]:
    read, write = wintypes.HANDLE(), wintypes.HANDLE()
    _check(_kernel32.CreatePipe(ctypes.byref(read), ctypes.byref(write), None, 0))
    return read, write


class ConPty:
    """A pseudo console and the program running in it.

    The console starts at once and the program with `start`. Starting the console can
    take seconds when other software hooks into it, so one can be made in advance;
    `discard` disposes of a console no program was started in.

    One thread should call `read` until it returns b"", even after `close_console`:
    before Windows 11 24H2, closing waits until the remaining output is read.
    `release` frees the handles once no other call is in progress.
    """

    def __init__(self, cols: int, rows: int) -> None:
        """Start the console. Raises OSError on failure."""
        self._console: ctypes.c_void_p | None = None
        self._console_lock = threading.Lock()
        self._handles: list[wintypes.HANDLE] = []
        self._buffer = ctypes.create_string_buffer(_READ_SIZE)
        try:
            self._start_console(cols, rows)
        except OSError:
            self.release()
            raise

    def _start_console(self, cols: int, rows: int) -> None:
        console_input, self._input = _pipe()
        self._handles += [console_input, self._input]
        self._output, console_output = _pipe()
        self._handles += [self._output, console_output]
        console = ctypes.c_void_p()
        result = _kernel32.CreatePseudoConsole(
            _COORD(cols, rows), console_input, console_output, 0, ctypes.byref(console)
        )
        if result < 0:
            raise ctypes.WinError(result & 0xFFFF)
        self._console = console
        # The console has its own copies; ours would keep the pipes from ending.
        for handle in (console_input, console_output):
            _kernel32.CloseHandle(handle)
            self._handles.remove(handle)

    def start(self, command_line: str, cwd: str, env: dict[str, str]) -> None:
        """Start the program. Raises OSError on failure, which discards the console."""
        try:
            self._start_program(command_line, cwd, env)
        except OSError:
            self.discard()
            raise

    def _start_program(self, command_line: str, cwd: str, env: dict[str, str]) -> None:
        # Children inherit an "ignore Ctrl+C" flag that some launchers set on us.
        _kernel32.SetConsoleCtrlHandler(None, False)
        console = self._console
        size = ctypes.c_size_t()
        _kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        _check(
            _kernel32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size))
        )
        try:
            _check(
                _kernel32.UpdateProcThreadAttribute(
                    attributes, 0, _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                    console, ctypes.sizeof(console), None, None,
                )  # fmt: skip
            )
            startup = _STARTUPINFOEXW(cb=ctypes.sizeof(_STARTUPINFOEXW))
            # Without this flag the program would write to our own stdout.
            startup.dwFlags = _STARTF_USESTDHANDLES
            startup.lpAttributeList = ctypes.addressof(attributes)
            # Windows looks variables up in this order.
            names = sorted(env, key=str.upper)
            block = "".join(f"{name}={env[name]}\0" for name in names)
            process = _PROCESS_INFORMATION()
            _check(
                _kernel32.CreateProcessW(
                    None, ctypes.create_unicode_buffer(command_line), None, None, False,
                    _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT,
                    ctypes.create_unicode_buffer(block), cwd,
                    ctypes.byref(startup), ctypes.byref(process),
                )  # fmt: skip
            )
        finally:
            _kernel32.DeleteProcThreadAttributeList(attributes)
        _kernel32.CloseHandle(process.hThread)
        self._process = wintypes.HANDLE(process.hProcess)
        self.pid: int = process.dwProcessId
        self._stop_event = wintypes.HANDLE(_kernel32.CreateEventW(None, True, False, None))
        self._handles += [self._process, self._stop_event]

    def read(self) -> bytes:
        """Block for output; b"" once the console has closed."""
        count = wintypes.DWORD()
        while _kernel32.ReadFile(
            self._output, self._buffer, _READ_SIZE, ctypes.byref(count), None
        ):
            if count.value:
                return self._buffer.raw[: count.value]
        return b""

    def write(self, data: bytes) -> bool:
        """Block until all of `data` is written; False once the console has closed."""
        while data:
            count = wintypes.DWORD()
            if not _kernel32.WriteFile(
                self._input, data, len(data), ctypes.byref(count), None
            ):
                return False
            data = data[count.value :]
        return True

    def resize(self, cols: int, rows: int) -> None:
        with self._console_lock:
            if self._console is not None:
                _kernel32.ResizePseudoConsole(self._console, _COORD(cols, rows))

    def request_stop(self) -> None:
        """Make `wait_for_exit_or_stop` return."""
        _kernel32.SetEvent(self._stop_event)

    def wait_for_exit_or_stop(self) -> None:
        handles = (wintypes.HANDLE * 2)(self._process.value, self._stop_event.value)
        _kernel32.WaitForMultipleObjects(2, handles, False, _INFINITE)

    def wait_for_exit(self, milliseconds: int) -> bool:
        return _kernel32.WaitForSingleObject(self._process, milliseconds) == _WAIT_OBJECT_0

    def exit_code(self) -> int:
        code = wintypes.DWORD()
        _kernel32.GetExitCodeProcess(self._process, ctypes.byref(code))
        return code.value

    def terminate(self) -> None:
        _kernel32.TerminateProcess(self._process, 1)

    def close_console(self) -> None:
        """Close the console, telling every program attached to it to exit."""
        with self._console_lock:
            console, self._console = self._console, None
        if console is not None:
            _kernel32.ClosePseudoConsole(console)

    def discard(self) -> None:
        """Dispose of the console when no program was started in it."""

        def run() -> None:
            self.close_console()
            self.release()

        # Closing can block while the console is still starting up.
        threading.Thread(target=run, daemon=True).start()

    def release(self) -> None:
        while self._handles:
            _kernel32.CloseHandle(self._handles.pop())
