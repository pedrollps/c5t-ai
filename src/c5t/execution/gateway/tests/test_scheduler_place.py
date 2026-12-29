"""The gateway asks the scheduler where a local worker turn runs: GPU slot, CPU copy or not now."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.execution.gateway.config import ConfigError
from c5t.execution.gateway.tests.conftest import make_config, make_service, read_receipts, user
from c5t.execution.scheduler.placement import Placer
from c5t.execution.scheduler.queue import Queue


def _placer(cpu_model: str = "") -> Placer:
    return Placer("big", 6000, Queue(worker_room_mib=7000, ram_free_mib=20000), cpu_model)


def test_a_free_slot_runs_the_worker_model_and_gives_it_back(tmp_path: Path) -> None:
    svc = make_service(tmp_path)
    svc.placer = _placer("small")
    result = svc.turn(user("fix it"))  # the fake router picks big
    assert result.run.ok and result.decision.model == "big"
    assert svc.placer.queue.gpu_busy is None  # the slot came back after the turn


def test_a_busy_slot_sends_the_turn_to_the_cpu_copy(tmp_path: Path) -> None:
    svc = make_service(tmp_path)
    svc.placer = _placer("small")
    holder = svc.placer.take("big")  # another turn holds the GPU slot
    result = svc.turn(user("fix it"))
    assert result.run.ok and result.decision.model == "small"
    assert result.decision.source == "scheduler" and result.decision.reason.startswith("cpu")
    assert read_receipts(svc.config.receipts)[-1]["model"]["requested"] == "small"
    svc.placer.done(holder)
    assert svc.placer.queue.gpu_busy is None and not svc.placer.queue.cpu_running


def test_a_busy_slot_without_a_cpu_copy_refuses_the_turn(tmp_path: Path) -> None:
    svc = make_service(tmp_path)
    svc.placer = _placer()
    svc.placer.take("big")
    result = svc.turn(user("fix it"))
    assert not result.run.ok and result.run.error.startswith("scheduler: worker slot busy")
    assert not svc.placer.queue.waiting  # refused, not left waiting


def test_other_models_pass_through(tmp_path: Path) -> None:
    svc = make_service(tmp_path)
    svc.placer = _placer()
    svc.placer.take("big")
    assert svc.turn(user("/big x")).run.ok is False  # big still waits for the slot
    placed = svc.placer.take("small")
    assert placed.where == "not planned" and placed.model == "small"


def test_config_checks_the_cpu_model(tmp_path: Path) -> None:
    extra = '[scheduler]\nconfig = "sched.toml"\ncpu_model = "small"\n'
    config = make_config(tmp_path, extra=extra)
    assert config.scheduler.sched == tmp_path / "sched.toml"
    assert config.scheduler.cpu_model == "small"
    with pytest.raises(ConfigError, match="CPU model"):
        make_config(tmp_path, extra='[scheduler]\ncpu_model = "nope"\n')
    assert make_config(tmp_path).scheduler.sched is None
