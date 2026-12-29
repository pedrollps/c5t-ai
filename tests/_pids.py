"""Process liveness checks shared by the process-tree kill tests."""

from __future__ import annotations

import ctypes
import os
import time


def is_pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    handle = kernel32.OpenProcess(0x00100000, 0, pid)  # SYNCHRONIZE
    if not handle:
        return ctypes.get_last_error() != 87
    try:
        return kernel32.WaitForSingleObject(handle, 0) == 0x00000102  # WAIT_TIMEOUT
    finally:
        kernel32.CloseHandle(handle)


def wait_dead(pid: int, timeout_s: float = 10) -> bool:
    """True once pid is gone; a killed tree can take a moment to be reaped."""
    deadline = time.monotonic() + timeout_s
    while is_pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not is_pid_alive(pid)
