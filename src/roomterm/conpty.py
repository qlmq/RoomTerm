"""Minimal binding to the Windows pseudo console (ConPTY) API.

https://learn.microsoft.com/windows/console/creating-a-pseudoconsole-session
Calls that block release the GIL, so each can have a thread of its own.

CreatePseudoConsole starts the console, conhost.exe, in a way that makes Windows show the
busy cursor for some seconds. So `_start_quietly` does the same as that function, as in
https://github.com/microsoft/terminal/blob/main/src/winconpty/winconpty.cpp, but without
the cursor. That is not a documented interface: CreatePseudoConsole is used if it fails.
"""

from __future__ import annotations

import ctypes
import os
import threading
from ctypes import wintypes

_READ_SIZE = 64 * 1024
_STARTF_FORCEOFFFEEDBACK = 0x0080
_STARTF_USESTDHANDLES = 0x0100
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
_PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
_HANDLE_FLAG_INHERIT = 1
_HEAP_ZERO_MEMORY = 8
_GENERIC_ALL = 0x10000000
_GENERIC_READ_WRITE = 0xC0000000
_SYNCHRONIZE = 0x00100000
_FILE_SHARE_ALL = 7
_FILE_SYNCHRONOUS_IO_NONALERT = 0x20
_OBJ_INHERIT = 0x02
_OBJ_CASE_INSENSITIVE = 0x40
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


class _UNICODE_STRING(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.USHORT),
        ("MaximumLength", wintypes.USHORT),
        ("Buffer", wintypes.LPWSTR),
    ]


class _OBJECT_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.ULONG),
        ("RootDirectory", wintypes.HANDLE),
        ("ObjectName", ctypes.POINTER(_UNICODE_STRING)),
        ("Attributes", wintypes.ULONG),
        ("SecurityDescriptor", ctypes.c_void_p),
        ("SecurityQualityOfService", ctypes.c_void_p),
    ]


class _PseudoConsole(ctypes.Structure):
    """What the handle of a pseudo console points to."""

    _fields_ = [
        ("hSignal", wintypes.HANDLE),
        ("hPtyReference", wintypes.HANDLE),
        ("hConPtyProcess", wintypes.HANDLE),
    ]


_ntdll = ctypes.WinDLL("ntdll")
_ntdll.NtOpenFile.argtypes = (
    ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, ctypes.POINTER(_OBJECT_ATTRIBUTES),
    ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG,
)  # fmt: skip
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
_declare("SetHandleInformation", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD)
_declare("GetProcessHeap", wintypes.HANDLE)
_declare("HeapAlloc", ctypes.c_void_p, wintypes.HANDLE, wintypes.DWORD, ctypes.c_size_t)
_declare("SetConsoleCtrlHandler", wintypes.BOOL, ctypes.c_void_p, wintypes.BOOL)


def _check(succeeded: int) -> None:
    if not succeeded:
        raise ctypes.WinError(ctypes.get_last_error())


def _pipe() -> tuple[wintypes.HANDLE, wintypes.HANDLE]:
    read, write = wintypes.HANDLE(), wintypes.HANDLE()
    _check(_kernel32.CreatePipe(ctypes.byref(read), ctypes.byref(write), None, 0))
    return read, write


def _create_process(
    command_line: str,
    attribute: int,
    value,
    size: int,
    *,
    application: str | None = None,
    handles: tuple = (None, None),
    env: dict[str, str] | None = None,
    cwd: str | None = None,
) -> _PROCESS_INFORMATION:
    """Start a program with this value of the attribute, and with the handles, if any, as
    its input and output."""
    needed = ctypes.c_size_t()
    _kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(needed))
    attributes = ctypes.create_string_buffer(needed.value)
    _check(_kernel32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(needed)))
    try:
        _check(
            _kernel32.UpdateProcThreadAttribute(
                attributes, 0, attribute, value, size, None, None
            )
        )
        startup = _STARTUPINFOEXW(cb=ctypes.sizeof(_STARTUPINFOEXW))
        # Without the first flag a program in a console would write to our own stdout.
        startup.dwFlags = _STARTF_USESTDHANDLES | _STARTF_FORCEOFFFEEDBACK
        startup.hStdInput, startup.hStdOutput = handles
        startup.hStdError = startup.hStdOutput
        startup.lpAttributeList = ctypes.addressof(attributes)
        block = None
        if env is not None:
            # Windows looks variables up in this order.
            names = sorted(env, key=str.upper)
            block = ctypes.create_unicode_buffer("".join(f"{n}={env[n]}\0" for n in names))
        process = _PROCESS_INFORMATION()
        _check(
            _kernel32.CreateProcessW(
                application, ctypes.create_unicode_buffer(command_line), None, None,
                attribute == _PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT,
                block, cwd, ctypes.byref(startup), ctypes.byref(process),
            )  # fmt: skip
        )
    finally:
        _kernel32.DeleteProcThreadAttributeList(attributes)
    _kernel32.CloseHandle(process.hThread)
    return process


def _open_console_driver(
    name: str, access: int, parent, attributes: int, options: int
) -> wintypes.HANDLE:
    text = _UNICODE_STRING(len(name) * 2, len(name) * 2 + 2, name)
    where = _OBJECT_ATTRIBUTES(
        ctypes.sizeof(_OBJECT_ATTRIBUTES), parent, ctypes.pointer(text),
        _OBJ_CASE_INSENSITIVE | attributes, None, None,
    )  # fmt: skip
    handle = wintypes.HANDLE()
    status = _ntdll.NtOpenFile(
        ctypes.byref(handle), access, ctypes.byref(where), (ctypes.c_void_p * 2)(),
        _FILE_SHARE_ALL, options,
    )  # fmt: skip
    if status < 0:
        raise OSError(f"The console driver returned {status & 0xFFFFFFFF:#x}")
    return handle


def _start_quietly(cols: int, rows: int, console_input, console_output) -> ctypes.c_void_p:
    """Do the same as CreatePseudoConsole, but without the busy cursor. Raises OSError."""
    ours, inherited = [], [console_input, console_output]
    try:
        server = _open_console_driver(
            "\\Device\\ConDrv\\Server", _GENERIC_ALL, None, _OBJ_INHERIT, 0
        )
        inherited.append(server)
        reference = _open_console_driver(
            "\\Reference", _GENERIC_READ_WRITE | _SYNCHRONIZE, server, 0,
            _FILE_SYNCHRONOUS_IO_NONALERT,
        )  # fmt: skip
        ours.append(reference)
        console_signal, signal = _pipe()
        ours.append(signal)
        inherited.append(console_signal)
        for handle in inherited:
            _check(
                _kernel32.SetHandleInformation(
                    handle, _HANDLE_FLAG_INHERIT, _HANDLE_FLAG_INHERIT
                )
            )
        handles = (wintypes.HANDLE * len(inherited))(*(handle.value for handle in inherited))
        system = os.environ.get("SystemRoot", r"C:\Windows")
        path = os.path.join(system, "System32", "conhost.exe")
        process = _create_process(
            f'"{path}" --headless --width {cols} --height {rows}'
            f" --signal {console_signal.value:#x} --server {server.value:#x}",
            _PROC_THREAD_ATTRIBUTE_HANDLE_LIST, handles, ctypes.sizeof(handles),
            application=path, handles=(console_input, console_output),
        )  # fmt: skip
        ours.append(wintypes.HANDLE(process.hProcess))
        # ClosePseudoConsole frees it.
        address = _kernel32.HeapAlloc(
            _kernel32.GetProcessHeap(), _HEAP_ZERO_MEMORY, ctypes.sizeof(_PseudoConsole)
        )
        if not address:
            raise OSError("Out of memory")
        console = _PseudoConsole.from_address(address)
        console.hSignal, console.hPtyReference = signal.value, reference.value
        console.hConPtyProcess = process.hProcess
        ours.clear()
        return ctypes.c_void_p(address)
    finally:
        for handle in ours + inherited[2:]:
            _kernel32.CloseHandle(handle)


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
        try:
            console = _start_quietly(cols, rows, console_input, console_output)
        except OSError:
            console = ctypes.c_void_p()
            result = _kernel32.CreatePseudoConsole(
                _COORD(cols, rows), console_input, console_output, 0, ctypes.byref(console)
            )
            if result < 0:
                raise ctypes.WinError(result & 0xFFFF) from None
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
        process = _create_process(
            command_line, _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, console, ctypes.sizeof(console),
            env=env, cwd=cwd,
        )  # fmt: skip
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
