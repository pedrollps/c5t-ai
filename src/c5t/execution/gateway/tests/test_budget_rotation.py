"""Tests for the task budget with its final reserve, model rotation, and the status line."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.execution.gateway.budget import FINISH_NOTE, Budget, BudgetConfig, _total
from c5t.execution.gateway.config import ConfigError
from c5t.execution.gateway.rotation import Rotation, RotationConfig
from c5t.execution.gateway.routing import Decision
from c5t.execution.gateway.status_line import status_line
from c5t.execution.gateway.tests.conftest import make_service, read_receipts, user


def test_plan_goes_then_finishes_then_stops() -> None:
    b = Budget(BudgetConfig(task_tokens=3000, reserve_tokens=1000, expected_output=500))
    assert b.plan("t", "small", "x" * 400).action == "go"  # 600 needed, 3000 - 1000 left
    b.spend("t", "small", {"input_tokens": 1500, "output_tokens": 200}, "", "")
    plan = b.plan("t", "small", "x" * 400)
    assert plan.action == "finish" and plan.left == 1300
    b.spend("t", "small", {"total_tokens": 1400}, "", "")
    assert b.plan("t", "small", "x").action == "stop"
    assert b.plan("other", "small", "x").action == "go"  # budgets are per task
    assert Budget(BudgetConfig()).plan("t", "m", "x").action == "go"  # no budget = unlimited


def test_worker_budget_and_estimated_counts(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.json"
    b = Budget(BudgetConfig(worker_tokens={"big": 100}, ledger=ledger))
    used = b.spend("t", "big", None, "p" * 200, "a" * 200)  # no report: chars / 4
    assert used == 100 and b.plan("", "big", "x").action == "stop"
    assert b.snapshot()["estimated_tasks"] == ["t"]
    again = Budget(BudgetConfig(worker_tokens={"big": 100}, ledger=ledger))
    assert again.snapshot()["spent"]["worker"] == {"big": 100}  # survives a restart
    assert json.loads(ledger.read_text("utf-8"))["spent"]["task"] == {"t": 100}
    assert _total({"source": "none"}) is None


def test_rotation_order_cooldown_and_log() -> None:
    now = [100.0]
    r = Rotation(RotationConfig(True, 60.0, ()), ["a", "b", "c"], clock=lambda: now[0])
    assert r.candidates("b") == ["b", "c", "a"]
    r.failed("c", "a", "exit 4")
    assert r.candidates("b") == ["b", "a"]
    now[0] = 161.0
    assert r.candidates("b") == ["b", "c", "a"]  # back after the cool-down
    assert r.log[0].record()["failed"] == "c"
    assert Rotation(RotationConfig(), ["a", "b"]).candidates("a") == ["a"]  # off by default


ROTATE = "\n[rotation]\nenabled = true\ncooldown_s = 600\n"
BUDGET = "\n[budget]\ntask_tokens = 900\nreserve_tokens = 600\nexpected_output = 100\n"


def test_service_rotates_past_a_failing_model(tmp_path: Path) -> None:
    svc = make_service(tmp_path, extra=ROTATE)
    result = svc.turn(user("DOWN:big fix it"))  # the fake router picks big
    assert result.run.ok and result.decision.model == "small"
    assert result.decision.source == "rotation"
    receipt = read_receipts(svc.config.receipts)[-1]
    assert receipt["detail"]["rotation"][0]["failed"] == "big"
    assert receipt["model"]["requested"] == "small"


def test_service_budget_finish_note_then_stop(tmp_path: Path) -> None:
    svc = make_service(tmp_path, extra=BUDGET)
    first = svc.turn(user("hello"), task="T1")
    assert first.run.ok and FINISH_NOTE not in first.content
    big = svc.turn(user("y" * 1200), task="T1")  # needs more than is left above the reserve
    assert FINISH_NOTE.split(":")[0] in big.content
    for _ in range(3):
        last = svc.turn(user("y" * 1200), task="T1")
    assert last.run.error.startswith("budget:") and not last.run.ok
    receipt = read_receipts(svc.config.receipts)[-1]
    assert receipt["detail"]["budget"] == "budget stop" and receipt["detail"]["task"] == "T1"


def test_status_line_is_off_by_default_and_shown_when_on(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    plain = make_service(tmp_path / "a").turn(user("hi"))
    assert not plain.content.startswith("[c5t]")
    svc = make_service(tmp_path / "b", extra=ROTATE)
    svc.config = svc.config.__class__(**{**svc.config.__dict__, "status_line": True})
    shown = svc.turn(user("DOWN:big hi"))
    assert shown.content.splitlines()[0].startswith("[c5t] worker · small · rotation")
    assert "rotated 1x" in shown.content.splitlines()[0]
    d = Decision("worker", "small", "router", confidence=0.876)
    assert (
        status_line(d, budget="budget finish")
        == "[c5t] worker · small · router · 0.88 · budget finish"
    )


def test_config_checks_budget_and_rotation_models(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not in"):
        make_service(tmp_path, extra='\n[rotation]\norder = ["nope"]\n')
    with pytest.raises(ConfigError, match=">= 0"):
        make_service(tmp_path, extra="\n[budget]\ntask_tokens = -1\n")


def test_shared_budget_and_aliases(tmp_path):
    config = BudgetConfig(task_tokens=10, ledger=tmp_path / "shared.json")
    first, second = Budget(config), Budget(config)
    assert first.spend("t", "m", {"prompt_tokens": 4, "input_tokens": 4}, "", "") == 4
    assert second.spend("t", "m", {"total_tokens": -9}, "p", "") == 1
    assert first.left("t", "m") == 5
    assert _total({"output_tokens": True}) is None
    assert second.snapshot()["spent"]["worker"] == {"m": 5}
