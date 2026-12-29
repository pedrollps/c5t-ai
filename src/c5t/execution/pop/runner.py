"""Runs one command on Pop with limits and sandbox, kills what is left, says what it used."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import limits as lim
from . import sandbox


@dataclass
class Record:
    exit_code: int | None
    timed_out: bool
    seconds: float
    limits_way: str  # "systemd-scope" or "rlimit"
    sandbox: str  # "bwrap" or "none"
    limits: dict = field(default_factory=dict)
    not_capped: list[str] = field(default_factory=list)  # asked for, but this way can't cap it
    argv: list[str] = field(default_factory=list)
    error: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass(frozen=True)
class Options:
    worktree: Path
    limits: lim.Limits = lim.Limits()  # noqa: RUF009 (Limits is frozen, one shared default is safe)
    timeout_s: float = 1800.0
    use_systemd: bool | None = None  # None = use it when the user manager answers
    use_bwrap: bool = False
    writable: tuple[Path, ...] = ()
    hide: tuple[Path, ...] = ()
    share_net: bool = True


def build_argv(argv: Sequence[str], opts: Options, scope_ok: bool, unit: str) -> tuple[list, str]:
    out, way = list(argv), "none"
    if opts.use_bwrap:
        found = sandbox.bwrap_path()
        if not found or not sandbox.bwrap_works(found):
            raise RuntimeError("bubblewrap asked for but missing or blocked (AppArmor userns?)")
        out = sandbox.bwrap_argv(
            found, out, opts.worktree, opts.writable, opts.hide, opts.share_net
        )
        way = "bwrap"
    if scope_ok:
        out = lim.scope_argv(opts.limits, unit, out)
    return out, way


def uncapped(limits: lim.Limits, scope_ok: bool) -> list[str]:
    """Without a systemd scope, tree memory and task caps can't be set: say so, don't pretend."""
    if scope_ok:
        return []
    out = ["tasks"] if limits.tasks else []
    if limits.memory_bytes and not limits.address_space:
        out.append("memory_bytes")
    return out


def run(
    argv: Sequence[str],
    opts: Options,
    stdout_path: Path,
    stderr_path: Path,
    env: Mapping[str, str] | None = None,
) -> Record:
    if not sys.platform.startswith("linux"):
        raise OSError("Pop runner requires Linux process limits")
    scope_ok = lim.systemd_ready() if opts.use_systemd is None else opts.use_systemd
    unit = lim.unit_name()
    full, box = build_argv(argv, opts, scope_ok, unit)
    way = "systemd-scope" if scope_ok else "rlimit"
    rec = Record(None, False, 0.0, way, box, opts.limits.as_dict(), uncapped(opts.limits, scope_ok))
    rec.argv = full
    started = time.monotonic()
    with stdout_path.open("wb") as out, stderr_path.open("wb") as err:
        try:
            proc = subprocess.Popen(  # noqa: S603 - argv built here, no shell
                full,
                cwd=opts.worktree,
                env=None if env is None else dict(env),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                start_new_session=True,
                preexec_fn=lambda: lim.apply_rlimits(opts.limits),  # noqa: PLW1509
            )
        except OSError as exc:
            rec.error = f"could not start {full[0]}: {exc}"
            return rec
        try:
            rec.exit_code = proc.wait(timeout=opts.timeout_s)
        except subprocess.TimeoutExpired:
            rec.timed_out = True
        _kill_rest(proc, scope_ok, unit)
    rec.seconds = round(time.monotonic() - started, 3)
    return rec


def _kill_rest(proc: subprocess.Popen, scope_ok: bool, unit: str) -> None:
    """Whatever the run left behind dies with it, like a closed Job Object."""
    if scope_ok:
        lim.stop_scope(unit)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
