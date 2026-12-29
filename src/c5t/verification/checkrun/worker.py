"""Bound a trusted POSIX sandbox supervisor and consume only its validated JSON lines."""

import json
import os
import selectors
import signal
import subprocess
from contextlib import suppress
from time import monotonic


class Worker:
    """The command must run the isolated agent and validator, never pipe agent stdout directly."""

    def __init__(self, command, cwd):
        self.command = command
        self.cwd = cwd
        self.proc = None
        self.buffer = bytearray()
        self.selector = None

    def start(self, deadline):
        if os.name != "posix" or self.proc is not None:
            raise RuntimeError("requires a fresh POSIX supervisor")
        self.deadline = deadline
        self.proc = subprocess.Popen(  # noqa: S603 (trusted runner argv, no shell)
            self.command,
            cwd=self.cwd,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            env=dict(os.environ, C5T_DEADLINE=str(deadline)),
        )
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.proc.stdout, selectors.EVENT_READ)

    def receive(self, remaining):
        end = min(self.deadline, monotonic() + remaining)
        while b"\n" not in self.buffer:
            timeout = end - monotonic()
            if timeout <= 0 or not self.selector.select(timeout):
                return None
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                if self.buffer:
                    raise ValueError("incomplete validation record")
                return None
            self.buffer.extend(chunk)
            if len(self.buffer) > 8 * 1024 * 1024:
                raise ValueError("oversize validation record")
        line, _, self.buffer = self.buffer.partition(b"\n")
        row = json.loads(line)
        return row["validation_rmse"], row["model"].encode(), row["report"].encode()

    def stop(self):
        if self.selector:
            self.selector.close()
        if self.proc:
            with suppress(ProcessLookupError):
                os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.stdout.close()
            self.proc.wait()
