"""Where the gateway's next local worker turn runs: the GPU slot, the CPU copy, or not now.

Built once from the measured plan (``c5t-sched probe`` numbers and sched.toml): the worker slot's
room on the GPU and the free RAM. A turn for the scheduler's worker model asks for the slot;
while another turn holds it, the turn goes to the CPU copy of the model when the gateway names
one (``cpu_model``) and RAM allows, otherwise it is refused with the reason, never queued behind
a request that may take minutes. A model the scheduler doesn't plan for passes through. Each
turn gives its place back when it ends. Every decision stays in the queue's log.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path

from .budget import plan
from .config import load
from .probe import Machine, machine
from .queue import Job, Queue


@dataclass(frozen=True)
class Place:
    model: str  # the model to run (the CPU copy's name when it went to the CPU)
    where: str  # gpu, cpu, wait or "not planned"
    why: str
    job: str = ""


@dataclass
class Placer:
    worker: str
    need_mib: int
    queue: Queue
    cpu_model: str = ""
    lines: list[str] = field(default_factory=list)
    _ids: count = field(default_factory=count)

    @classmethod
    def from_config(
        cls, sched_toml: Path, cpu_model: str = "", probe: Callable[[], Machine] = machine
    ) -> Placer:
        reserve, models = load(sched_toml)
        found = probe()
        planned = plan(found, reserve, models["resident"], models["worker"], models["embedder"])
        room = planned.worker_room_mib if planned.fits and planned.worker_room_mib else 0
        ram = max(0, (found.ram_free_mib or 0) - models["embedder"].need_mib())
        queue = Queue(worker_room_mib=room, ram_free_mib=ram)
        need = models["worker"].need_mib()
        return cls(models["worker"].name, need, queue, cpu_model, planned.lines)

    def take(self, model: str) -> Place:
        if model != self.worker:
            return Place(model, "not planned", "the scheduler plans only its worker model")
        name = f"turn-{next(self._ids)}"
        mode = "gpu_or_cpu" if self.cpu_model else "gpu"
        where = self.queue.submit(Job(name, self.need_mib, self.need_mib, mode))
        why = self.queue.log[-1].get("why", "")
        if where == "wait":
            self.queue.withdraw(name)
            return Place(model, "wait", why or "the worker slot is busy")
        return Place(self.cpu_model if where == "cpu" else model, where, why, name)

    def done(self, place: Place) -> None:
        if place.job:
            self.queue.finish(place.job)
