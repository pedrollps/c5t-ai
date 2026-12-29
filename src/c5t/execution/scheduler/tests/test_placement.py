"""The placer: built from the measured plan; slot, CPU copy or refusal; the place comes back."""

from __future__ import annotations

from pathlib import Path

from c5t.execution.scheduler import placement
from c5t.execution.scheduler.placement import Placer
from c5t.execution.scheduler.probe import Machine

EXAMPLE = Path(placement.__file__).with_name("sched.example.toml")


def _machine(vram: int, ram_free: int) -> Machine:
    return Machine("RTX 5060", vram, 300, 32000, ram_free, 8)


def test_from_the_measured_plan() -> None:
    placer = Placer.from_config(EXAMPLE, "worker-cpu", probe=lambda: _machine(16000, 20000))
    assert placer.worker == "worker-8b-q4" and placer.queue.worker_room_mib > placer.need_mib
    first = placer.take("worker-8b-q4")
    assert (first.where, first.model) == ("gpu", "worker-8b-q4")
    second = placer.take("worker-8b-q4")
    assert (second.where, second.model) == ("cpu", "worker-cpu")
    placer.done(first)
    placer.done(second)
    assert placer.queue.gpu_busy is None and not placer.queue.cpu_running


def test_not_measured_or_too_small_never_uses_the_gpu() -> None:
    for vram in (None, 4000):
        placer = Placer.from_config(EXAMPLE, probe=lambda v=vram: _machine(v, 20000))
        assert placer.queue.worker_room_mib == 0
        place = placer.take("worker-8b-q4")
        assert place.where == "wait" and not placer.queue.waiting
