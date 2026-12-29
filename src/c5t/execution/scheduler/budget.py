"""The memory plan: what each local model needs, and whether it fits in what was measured.

A model's GPU need is its weights plus its KV cache plus a compute buffer. The KV cache is
2 (K and V) x layers x context x KV heads x head size x bytes per element; a quantized cache
(q8_0 is 34 bytes per 32 values, q4_0 18 per 32) shrinks it, and in llama.cpp a quantized V
cache needs flash attention on. The plan puts tev1 on the GPU for good, the embedder on the
CPU, and gives the rest of the GPU to one worker slot. If the worker doesn't fit, the plan
says how much is missing; it never shrinks anything silently.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .probe import Machine

BYTES_PER_VALUE = {
    "f32": 4.0,
    "f16": 2.0,
    "bf16": 2.0,
    "q8_0": 34 / 32,
    "q5_1": 24 / 32,
    "q5_0": 22 / 32,
    "q4_1": 20 / 32,
    "q4_0": 18 / 32,
    "iq4_nl": 18 / 32,
}
MIB = 1024 * 1024


@dataclass(frozen=True)
class Model:
    name: str
    file: str
    weights_mib: int  # the GGUF file's size is close enough
    layers: int
    kv_heads: int
    head_dim: int
    ctx: int
    cache: str = "q8_0"
    compute_mib: int = 300  # llama.cpp's scratch buffers; measure on the PC
    where: str = "gpu"  # gpu or cpu

    def kv_mib(self) -> int:
        values = 2 * self.layers * self.ctx * self.kv_heads * self.head_dim
        return round(values * BYTES_PER_VALUE[self.cache] / MIB)

    def need_mib(self) -> int:
        return self.weights_mib + self.kv_mib() + self.compute_mib


@dataclass
class Plan:
    machine: Machine
    reserve_mib: int  # what the desktop and driver use before any model starts
    resident: Model  # tev1, always on the GPU
    worker: Model  # the one worker slot
    embedder: Model  # on the CPU
    lines: list[str] = field(default_factory=list)
    fits: bool = False
    worker_room_mib: int | None = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["machine"] = self.machine.to_dict()
        for role in ("resident", "worker", "embedder"):
            model: Model = getattr(self, role)
            out[role] |= {"kv_mib": model.kv_mib(), "need_mib": model.need_mib()}
        return out


def max_ctx(model: Model, room_mib: int, step: int = 512) -> int:
    """The largest context (a multiple of step) at which the model fits in room_mib, or 0."""
    per_token = model.kv_mib() / model.ctx
    free = room_mib - model.weights_mib - model.compute_mib
    return max(0, int(free / per_token) // step * step) if per_token else 0


def plan(
    machine: Machine, reserve_mib: int, resident: Model, worker: Model, embedder: Model
) -> Plan:
    out = Plan(machine, reserve_mib, resident, worker, embedder)
    if machine.vram_total_mib is None or machine.ram_total_mib is None:
        out.lines.append("not measured: run c5t-sched probe on the PC (nvidia-smi and RAM)")
        return out
    if machine.vram_used_mib is not None and machine.vram_used_mib > reserve_mib:
        out.lines.append(
            f"the GPU already has {machine.vram_used_mib} MiB in use (reserve says "
            f"{reserve_mib}): close other GPU programs or raise the reserve"
        )
    room = machine.vram_total_mib - reserve_mib - resident.need_mib()
    out.worker_room_mib = room
    out.lines.append(
        f"GPU {machine.vram_total_mib} MiB - reserve {reserve_mib} - {resident.name} "
        f"{resident.need_mib()} = {room} MiB for the worker slot"
    )
    gap = worker.need_mib() - room
    out.fits = gap <= 0
    out.lines.append(
        f"worker {worker.name}: {worker.need_mib()} MiB "
        f"({worker.weights_mib} weights + {worker.kv_mib()} KV {worker.cache} at {worker.ctx} "
        f"+ {worker.compute_mib} compute): " + ("fits" if out.fits else f"{gap} MiB short")
    )
    if not out.fits:
        ctx = max_ctx(worker, room)
        out.lines.append(
            f"the worker fits with a context of {ctx} tokens"
            if ctx
            else "the worker's weights alone don't fit: a smaller model or fewer GPU layers"
        )
    ram_left = machine.ram_total_mib - embedder.need_mib()
    out.lines.append(
        f"embedder {embedder.name} on CPU: {embedder.need_mib()} MiB of RAM, "
        f"{ram_left} MiB left of {machine.ram_total_mib}"
    )
    return out
