"""The sense checks: units agree, nothing is created, nothing passes a physical limit."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from c5t.verification.packs.sense import quantities
from c5t.verification.packs.sense.checks import CHECKS
from c5t.verification.packs.sense.cli import main

pytest.importorskip("pint", reason="the sense pack needs Pint")
HERE = Path(".")


def q(value: float, unit: str) -> dict:
    return {"value": value, "unit": unit}


def run(check: str, data: dict) -> tuple[str, str]:
    result = CHECKS[check](data, HERE)
    if result.status.value == "PASS":
        assert result.evidence["reference"]["kind"] == "rule"
    return result.status.value, result.reason


def test_units() -> None:
    assert run("sense.units", {"terms": [q(2, "N*m"), q(3, "J")], "expect": "kJ"})[0] == "PASS"
    status, why = run("sense.units", {"terms": [q(2, "N"), q(3, "J")]})
    assert status == "FAIL" and "differ" in why
    assert run("sense.units", {"terms": [q(1, "J")]})[1].startswith("bad input")
    assert run("sense.units", {"terms": [q(1, "J"), q(1, "furlongz")]})[1].startswith("bad input")
    assert run("sense.units", {"terms": [q(1, "J"), {"value": "x", "unit": "J"}]})[0] == "FAIL"
    assert run("sense.units", {"terms": [q(1, "J"), {"unit": "J"}]})[0] == "FAIL"


def test_balance_catches_created_energy() -> None:
    good = {"inflow": [q(10, "kJ")], "outflow": [q(6000, "J")], "stored": [q(4, "kJ")]}
    assert run("sense.balance", good)[0] == "PASS"
    status, why = run("sense.balance", good | {"outflow": [q(9, "kJ")]})
    assert status == "FAIL" and why.startswith("creates")
    assert run("sense.balance", good | {"stored": []})[1].startswith("loses")
    assert run("sense.balance", good | {"stored": [q(1, "kg")]})[0] == "FAIL"
    assert run("sense.balance", good | {"stored": "x"})[0] == "FAIL"


def test_limits() -> None:
    assert run("sense.limits", {"quantity": "efficiency", **q(0.93, "")})[0] == "PASS"
    assert run("sense.limits", {"quantity": "efficiency", **q(1.2, "")})[0] == "FAIL"
    assert run("sense.limits", {"quantity": "absolute_temperature", **q(-5, "kelvin")})[0] == "FAIL"
    assert run("sense.limits", {"quantity": "speed", **q(4e8, "m/s")})[0] == "FAIL"
    bounds = {"min": q(0, "s"), "max": q(500, "ms"), **q(0.45, "s")}
    assert run("sense.limits", bounds)[0] == "PASS"
    assert run("sense.limits", {"max": q(1, "s"), **q(2, "s")})[0] == "FAIL"
    assert run("sense.limits", q(1, "s"))[1].startswith("bad input")
    assert run("sense.limits", {"quantity": "mass", **q(1, "s")})[1].startswith("bad input")


def test_missing_pint(monkeypatch) -> None:
    quantities.registry.cache_clear()
    monkeypatch.setitem(sys.modules, "pint", None)
    assert run("sense.units", {"terms": [q(1, "J"), q(1, "J")], "optional": True})[0] == "SKIPPED"
    assert run("sense.units", {"terms": [q(1, "J"), q(1, "J")]})[1] == "tool_missing: pint"
    monkeypatch.undo()
    quantities.registry.cache_clear()


def test_command_line(tmp_path, capsys) -> None:
    path = tmp_path / "in.json"
    path.write_text(json.dumps({"quantity": "efficiency", **q(0.5, "")}))
    assert main(["sense.limits", "--input", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"
