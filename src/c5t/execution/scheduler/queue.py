"""The job queue: one GPU worker slot, CPU fallback for jobs that allow it, the rest wait.

A job says whether it needs the GPU, can fall back to the CPU, or runs on the CPU, and what
it needs in MiB. When the worker slot is free and the job fits, it runs there; when the slot
is busy (or too small) and the job may use the CPU and there's RAM, it runs on the CPU;
otherwise it waits, higher priority first, then oldest first. Every decision is logged with
its reason. Same jobs in, same decisions out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Job:
    name: str
    gpu_mib: int = 0
    ram_mib: int = 0
    mode: str = "gpu_or_cpu"  # gpu, gpu_or_cpu, cpu
    priority: int = 0  # higher first

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("missing job name")
        if self.mode not in ("gpu", "gpu_or_cpu", "cpu"):
            raise ValueError("unknown job mode")
        if any(type(v) is not int or v < 0 for v in (self.gpu_mib, self.ram_mib)):
            raise ValueError("memory requests must be nonnegative integers")
        if type(self.priority) is not int:
            raise ValueError("priority must be an integer")


@dataclass
class Queue:
    worker_room_mib: int
    ram_free_mib: int
    gpu_busy: str | None = None
    cpu_running: dict[str, int] = field(default_factory=dict)  # job -> RAM MiB
    waiting: list[tuple[int, int, Job]] = field(default_factory=list)
    log: list[dict[str, Any]] = field(default_factory=list)
    _seq: int = 0

    def submit(self, job: Job) -> str:
        """Run the job now if it can; otherwise it waits. Returns gpu, cpu or wait."""
        if (
            job.name == self.gpu_busy
            or job.name in self.cpu_running
            or any(entry[2].name == job.name for entry in self.waiting)
        ):
            raise ValueError(f"job already active: {job.name}")
        where, why = self._place(job)
        self._start(job, where, why)
        if where == "wait":
            self._seq += 1
            self.waiting.append((-job.priority, self._seq, job))
            self.waiting.sort(key=lambda w: (w[0], w[1]))
        return where

    def withdraw(self, name: str) -> None:
        """A waiting job is given up (its caller won't wait); it leaves the queue."""
        self.waiting = [w for w in self.waiting if w[2].name != name]
        self.log.append({"job": name, "event": "withdrawn"})

    def finish(self, name: str) -> list[tuple[str, str]]:
        """A job ended; start whatever waiting jobs can now run (in queue order)."""
        if self.gpu_busy == name:
            self.gpu_busy = None
        self.cpu_running.pop(name, None)
        self.log.append({"job": name, "event": "done"})
        started, still = [], []
        for entry in self.waiting:
            where, why = self._place(entry[2])
            if where == "wait":
                still.append(entry)
            else:
                self._start(entry[2], where, why)
                started.append((entry[2].name, where))
        self.waiting = still
        return started

    def _place(self, job: Job) -> tuple[str, str]:
        ram_ok = job.ram_mib <= self.ram_free_mib - sum(self.cpu_running.values())
        if job.mode != "cpu":
            if job.gpu_mib > self.worker_room_mib and job.mode == "gpu":
                return "wait", f"needs {job.gpu_mib} MiB, the slot has {self.worker_room_mib}"
            if self.gpu_busy is None and job.gpu_mib <= self.worker_room_mib:
                return "gpu", "worker slot free and it fits"
            if job.mode == "gpu":
                return "wait", f"worker slot busy with {self.gpu_busy}"
        if ram_ok:
            return "cpu", "CPU fallback" if job.mode == "gpu_or_cpu" else "CPU job"
        return "wait", "not enough free RAM"

    def _start(self, job: Job, where: str, why: str) -> None:
        if where == "gpu":
            self.gpu_busy = job.name
        elif where == "cpu":
            self.cpu_running[job.name] = job.ram_mib
        self.log.append({"job": job.name, "event": where, "why": why})
