"""Talks to Kaggle through its official command: upload inputs, push, wait, download outputs."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from c5t.execution.offload.job import Job, JobError

STATUS = re.compile(r'has status "(?:KernelWorkerStatus\.)?([A-Z_]+)"')
DONE = {"COMPLETE", "ERROR", "CANCEL_REQUESTED", "CANCEL_ACKNOWLEDGED"}


class KaggleMissingError(RuntimeError):
    """The official kaggle command is not installed."""


def command() -> list[str]:
    if os.environ.get("C5T_KAGGLE"):
        return [os.environ["C5T_KAGGLE"]]
    beside = Path(sys.executable).with_name("kaggle.exe" if os.name == "nt" else "kaggle")
    found = str(beside) if beside.is_file() else shutil.which("kaggle")
    if not found:
        raise KaggleMissingError("kaggle")
    return [found]


def _run(args: list[str], timeout: float = 600) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - the kaggle command with fixed argv, no shell
        [*command(), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _must(done: subprocess.CompletedProcess, what: str) -> str:
    if done.returncode != 0:
        raise JobError(f"kaggle {what} failed: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout


def upload_inputs(job: Job, data: Path, note: str) -> str:
    """Creates the private inputs dataset the first time, a new version after that."""
    exists = _run(["datasets", "status", job.dataset]).returncode == 0
    if exists:
        _must(
            _run(["datasets", "version", "-p", str(data), "-m", note, "-r", "zip", "-q"]),
            "datasets version",
        )
        return "new version"
    _must(_run(["datasets", "create", "-p", str(data), "-r", "zip", "-q"]), "datasets create")
    return "created"


def wait_ready(job: Job, sleep: Callable[[float], None] = time.sleep, tries: int = 40) -> None:
    for _ in range(tries):
        if "ready" in _run(["datasets", "status", job.dataset]).stdout.lower():
            return
        sleep(15)
    raise JobError(f"dataset {job.dataset} never became ready")


def push(job: Job, code: Path) -> str:
    args = ["kernels", "push", "-p", str(code), "-t", str(job.timeout_s)]
    if job.accelerator != "none":
        args += ["--accelerator", job.accelerator]
    return _must(_run(args), "kernels push")


def status(job: Job) -> str:
    out = _must(_run(["kernels", "status", job.kernel]), "kernels status")
    m = STATUS.search(out)
    if not m:
        raise JobError(f"can't read the status from: {out.strip()[:200]}")
    return m.group(1)


def wait_done(job: Job, sleep: Callable[[float], None] = time.sleep, poll_s: float = 30) -> str:
    deadline = job.timeout_s + 1800
    waited = 0.0
    while waited <= deadline:
        state = status(job)
        if state in DONE:
            return state
        sleep(poll_s)
        waited += poll_s
    raise JobError(f"{job.kernel} still running after {deadline} s")


def download(job: Job, out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    _must(
        _run(["kernels", "output", job.kernel, "-p", str(out), "-o", "-q"], timeout=1800),
        "kernels output",
    )
    return out
