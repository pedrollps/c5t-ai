"""Windows Job Object used by the verifier to kill a measured program with all its children.

Moved unchanged out of ``verifier.py`` (file size limit); ``judge_*.py`` is judge surface.
"""

from __future__ import annotations

import ctypes
import subprocess


class _JobBasicLimitInfo(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JobIoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JobExtendedLimitInfo(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JobBasicLimitInfo),
        ("IoInfo", _JobIoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class WindowsJob:
    """Job Object: ``terminate`` kills the whole tree and ``close`` kills leftovers."""

    _KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMIT_INFORMATION = 9

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        self.kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        self.kernel32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        self.kernel32.SetInformationJobObject.restype = ctypes.c_bool
        self.kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.kernel32.AssignProcessToJobObject.restype = ctypes.c_bool
        self.kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        self.kernel32.TerminateJobObject.restype = ctypes.c_bool
        self.kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        self.kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        self.kernel32.CloseHandle.restype = ctypes.c_bool
        self.handle: int | None = self.kernel32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _JobExtendedLimitInfo()
        info.BasicLimitInformation.LimitFlags = self._KILL_ON_JOB_CLOSE
        if not self.kernel32.SetInformationJobObject(
            self.handle, self._EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
        ):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())
        raw_handle = getattr(process, "_handle", None)
        if not raw_handle or not self.kernel32.AssignProcessToJobObject(
            self.handle, ctypes.c_void_p(int(raw_handle))
        ):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self) -> None:
        handle = self.handle
        if handle:
            self.kernel32.TerminateJobObject(handle, 1)

    def wait(self, timeout_ms: int = 10_000) -> None:
        """Wait until every process assigned to the job has exited."""
        handle = self.handle
        if handle:
            self.kernel32.WaitForSingleObject(handle, timeout_ms)

    def close(self) -> None:
        if self.handle:
            self.kernel32.CloseHandle(self.handle)
            self.handle = None


def taskkill_path() -> str:
    """Resolve the system executable without searching the checkout or PATH."""
    import ntpath

    system = ctypes.create_unicode_buffer(32768)
    copied = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW(system, len(system))
    if not 0 < copied < len(system) or not ntpath.isabs(system.value):
        raise OSError("Cannot resolve the Windows system directory")
    return ntpath.join(system.value, "taskkill.exe")
