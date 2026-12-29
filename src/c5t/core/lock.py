"""A small cross-process file lock: exclusive create of a `.lock` file next to the target.

Standard library only (no filelock package). The lock file holds the owner's pid and start
time. Age alone does not evict an active local process.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from contextlib import contextmanager
from pathlib import Path


class LockTimeout(TimeoutError):
    """The lock stayed held by someone else for longer than the wait allowed."""


@contextmanager
def _guard(parent):
    """Serialize local lock-file mutations, without holding a directory through the job."""
    if os.name != "posix":
        yield
        return
    import fcntl

    fd = os.open(parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name != "posix":
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        return True
    return True


class FileLock:
    def __init__(
        self, target: Path, timeout_s: float = 10.0, stale_s: float = 300.0, poll_s: float = 0.05
    ) -> None:
        self.path = target.with_name(target.name + ".lock")
        self.timeout_s = timeout_s
        self.stale_s = stale_s
        self.poll_s = poll_s
        self._held = False

    def acquire(self) -> None:
        deadline = time.monotonic() + self.timeout_s
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            with _guard(self.path.parent):
                if self._try_create():
                    self._held = True
                    return
                self._drop_if_stale()
            if time.monotonic() >= deadline:
                raise LockTimeout(f"{self.path} is held by {self._owner() or 'someone else'}")
            time.sleep(self.poll_s)

    def release(self) -> None:
        if self._held:
            with _guard(self.path.parent):
                if self._record().get("owner") == self._token and self._pid == os.getpid():
                    self.path.unlink(missing_ok=True)
                self._held = False

    def _try_create(self) -> bool:
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            self._pid = os.getpid()
            self._token = secrets.token_hex(16)
            json.dump({"pid": self._pid, "since": time.time(), "owner": self._token}, handle)
        return True

    def _record(self) -> dict:
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _owner(self) -> str:
        return f"pid {self._record().get('pid')}"

    def _drop_if_stale(self) -> None:
        try:
            age = time.time() - self.path.stat().st_mtime
        except FileNotFoundError:
            return
        if age > self.stale_s and not _alive(self._record().get("pid")):
            self.path.unlink(missing_ok=True)

    def __enter__(self) -> FileLock:
        self.acquire()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()
