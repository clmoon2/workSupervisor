"""Active window detection using Windows APIs via ctypes.

Runs natively on Windows (or Windows Python from WSL2).
Returns the foreground window title and process name so we can
distinguish typing (editors, terminals, chat) from non-typing (games).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
from dataclasses import dataclass


@dataclass
class WindowInfo:
    title: str
    process_name: str
    pid: int


def _is_windows() -> bool:
    return sys.platform == "win32"


def get_active_window() -> WindowInfo | None:
    """Return info about the current foreground window, or None on failure."""
    if not _is_windows():
        return None

    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None

        # Window title
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value

        # Process ID
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

        # Process name from PID
        process_name = _get_process_name(kernel32, pid.value)

        return WindowInfo(title=title, process_name=process_name, pid=pid.value)

    except (OSError, AttributeError, ValueError):
        return None


def _get_process_name(kernel32: ctypes.WinDLL, pid: int) -> str:  # type: ignore[name-defined]
    """Get the executable name for a PID."""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    try:
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""

        try:
            # QueryFullProcessImageNameW gives us the full exe path
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.wintypes.DWORD(1024)
            result = kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size)
            )
            if result:
                # Extract just the filename from the full path
                path = buf.value
                return path.rsplit("\\", 1)[-1].lower()
            return ""
        finally:
            kernel32.CloseHandle(handle)
    except (OSError, ValueError):
        return ""
