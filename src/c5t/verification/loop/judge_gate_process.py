"""Contain gate commands and reap timed out process trees."""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import tempfile
import time
import warnings
from pathlib import Path
from typing import Any

from c5t.core.process import run_tool, start_tool
from c5t.verification.loop.judge_winjob import taskkill_path

COMMAND_TIMEOUT_S = 480


class GateError(RuntimeError):
    """A configuration or toolchain error that must stop the gate."""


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


class _JobBasicAccountingInfo(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", ctypes.c_uint32),
        ("TotalProcesses", ctypes.c_uint32),
        ("ActiveProcesses", ctypes.c_uint32),
        ("TotalTerminatedProcesses", ctypes.c_uint32),
    ]


class _WindowsJob:
    """Windows Job Object that kills the whole tree when terminated or closed."""

    _KILL_ON_JOB_CLOSE = 0x2000
    _BASIC_ACCOUNTING_INFORMATION = 1
    _EXTENDED_LIMIT_INFORMATION = 9

    def __init__(self, process: subprocess.Popen[str]) -> None:
        self.kernel32 = self._load_kernel32()
        self.handle: int | None = self.kernel32.CreateJobObjectW(None, None)
        if not self.handle:
            raise self._win_error("CreateJobObjectW failed")
        try:
            self._configure_and_assign(process)
        except OSError:
            self.close()
            raise

    @classmethod
    def _load_kernel32(cls) -> Any:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        kernel32.SetInformationJobObject.restype = ctypes.c_int
        kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.AssignProcessToJobObject.restype = ctypes.c_int
        kernel32.IsProcessInJob.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
        ]
        kernel32.IsProcessInJob.restype = ctypes.c_int
        kernel32.QueryInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        kernel32.QueryInformationJobObject.restype = ctypes.c_int
        kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.TerminateJobObject.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        return kernel32

    def _configure_and_assign(self, process: subprocess.Popen[str]) -> None:
        handle = self.handle
        if not handle:
            raise OSError(0, "job handle unavailable")
        info = _JobExtendedLimitInfo()
        info.BasicLimitInformation.LimitFlags = self._KILL_ON_JOB_CLOSE
        if not self.kernel32.SetInformationJobObject(
            handle,
            self._EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        ):
            raise self._win_error("SetInformationJobObject failed")
        raw_handle = getattr(process, "_handle", None)
        if not raw_handle:
            raise OSError(0, "process handle unavailable")
        process_handle = ctypes.c_void_p(int(raw_handle))
        if not self.kernel32.AssignProcessToJobObject(handle, process_handle):
            raise self._win_error("AssignProcessToJobObject failed")
        in_job = ctypes.c_int()
        if not self.kernel32.IsProcessInJob(process_handle, handle, ctypes.byref(in_job)):
            raise self._win_error("IsProcessInJob failed")
        if not in_job.value:
            raise OSError(0, "process was not assigned to the job object")

    @staticmethod
    def _win_error(message: str) -> OSError:
        err = ctypes.get_last_error()
        detail = f"{message}: {ctypes.FormatError(err).strip()}" if err else message
        return ctypes.WinError(err, detail)

    def _wait_until_empty(self, timeout_s: float) -> None:
        deadline = time.monotonic() + timeout_s
        acct = _JobBasicAccountingInfo()
        handle = self.handle
        if not handle:
            raise OSError(0, "job handle already closed")
        while True:
            if not self.kernel32.QueryInformationJobObject(
                handle,
                self._BASIC_ACCOUNTING_INFORMATION,
                ctypes.byref(acct),
                ctypes.sizeof(acct),
                None,
            ):
                raise self._win_error("QueryInformationJobObject failed")
            if acct.ActiveProcesses == 0:
                return
            if time.monotonic() >= deadline:
                raise OSError(
                    0,
                    f"job still has {acct.ActiveProcesses} active process(es) after {timeout_s}s",
                )
            time.sleep(0.02)

    def terminate(self, timeout_s: float = 5.0) -> None:
        handle = self.handle
        if not handle:
            raise OSError(0, "job handle already closed")
        try:
            if not self.kernel32.TerminateJobObject(handle, 1):
                raise self._win_error("TerminateJobObject failed")
            self._wait_until_empty(timeout_s)
        finally:
            self.close()

    def close(self) -> None:
        handle = self.handle
        if handle:
            self.handle = None
            self.kernel32.CloseHandle(handle)


def _safe_kill(process: subprocess.Popen[str]) -> None:
    try:
        process.kill()
    except OSError:
        return


def _reap_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    try:
        process.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        _safe_kill(process)
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            return


def _kill_windows_fallback(process: subprocess.Popen[str], reason: str) -> str:
    try:
        run_tool(
            [taskkill_path(), "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _safe_kill(process)
        _reap_process(process)
        return f"kill ({reason}; taskkill failed: {exc})"
    _reap_process(process)
    return f"taskkill ({reason})"


def _kill_posix_tree(process: subprocess.Popen[str]) -> str:  # pragma: no cover
    killpg = getattr(os, "killpg", None)
    sigkill = getattr(signal, "SIGKILL", None)
    if killpg is not None and sigkill is not None:
        try:
            killpg(process.pid, sigkill)
        except ProcessLookupError:
            _reap_process(process)
            return "killpg"
        except OSError as exc:
            _safe_kill(process)
            _reap_process(process)
            return f"kill (killpg failed: {exc})"
        _reap_process(process)
        return "killpg"
    _safe_kill(process)
    _reap_process(process)
    return "kill"


def _kill_process_tree(
    process: subprocess.Popen[str],
    job: _WindowsJob | None = None,
    job_error: str = "",
) -> str:
    """Kill the whole tree and return the mechanism used."""
    if os.name == "nt":
        if job is not None:
            try:
                job.terminate()
                _reap_process(process)
                return "job"
            except OSError as exc:
                return _kill_windows_fallback(process, f"job terminate failed: {exc}")
        reason = f"job init failed: {job_error}" if job_error else "job object unavailable"
        return _kill_windows_fallback(process, reason)
    return _kill_posix_tree(process)


def _read_output(stream: Any) -> str:
    try:
        stream.seek(0)  # type: ignore[attr-defined]
        value = stream.read()  # type: ignore[attr-defined]
    except (OSError, ValueError):
        return ""
    return value if isinstance(value, str) else str(value)


def _join_outputs(stdout_file: Any, stderr_file: Any) -> str:
    return "\n".join(
        part for part in (_read_output(stdout_file), _read_output(stderr_file)) if part
    ).strip()


def _popen_kwargs(
    cwd: Path,
    merged_env: dict[str, str],
    stdout_file: Any,
    stderr_file: Any,
) -> dict[str, object]:
    kwargs: dict[str, object] = {
        "cwd": cwd,
        "env": merged_env,
        "stdout": stdout_file,
        "stderr": stderr_file,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return kwargs


def _attach_windows_job(process: subprocess.Popen[str]) -> tuple[_WindowsJob | None, str]:
    if os.name != "nt" or process.poll() is not None:
        return None, ""
    try:
        return _WindowsJob(process), ""
    except OSError as exc:
        return None, str(exc)


def _format_timeout_detail(timeout: float, mechanism: str, output: str) -> str:
    detail = f"timeout after {timeout}s; killed process tree via {mechanism}"
    return f"{detail}: {output}" if output else detail


_CONTAINMENT_ENV = "C5T_CONTAINMENT"


def _require_posix_containment() -> None:
    """Refuse a POSIX gate without an explicit, documented containment mode."""
    if os.name == "nt":
        return
    if os.environ.get(_CONTAINMENT_ENV) != "pgid":
        raise GateError(
            "Linux containment is not implemented: set C5T_CONTAINMENT=pgid to run "
            "the degraded process-group mode (a process group is escapable with setsid "
            "and double-fork; cgroup containment is future work)"
        )
    warnings.warn(
        "C5T_CONTAINMENT=pgid: degraded containment; the process group can be escaped",
        RuntimeWarning,
        stacklevel=2,
    )


def run_command(
    argv: list[str],
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout_s: float | None = None,
) -> tuple[int, str]:
    _require_posix_containment()
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    timeout = timeout_s if timeout_s is not None else COMMAND_TIMEOUT_S
    with (
        tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stdout_file,
        tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stderr_file,
    ):
        kwargs = _popen_kwargs(cwd, merged_env, stdout_file, stderr_file)
        try:
            process = start_tool(argv, **kwargs)  # type: ignore[arg-type]
        except OSError as exc:
            return 127, str(exc)
        job, job_error = _attach_windows_job(process)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            mechanism = _kill_process_tree(process, job, job_error)
            output = _join_outputs(stdout_file, stderr_file)
            return 127, _format_timeout_detail(timeout, mechanism, output)
        finally:
            if job is not None:
                job.close()
            elif os.name != "nt":
                # Parity with kill-on-job-close: leftovers in the group die with the command.
                _kill_posix_tree(process)
        return process.returncode, _join_outputs(stdout_file, stderr_file)
