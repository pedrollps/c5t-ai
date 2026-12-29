"""Command line, bad input, and what happens when scikit-fem is missing."""

from __future__ import annotations

import builtins
import json
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.verification.packs.field import cli
from c5t.verification.packs.field.checks import CHECKS
from c5t.verification.packs.field.result import Status
from c5t.verification.packs.field.tests.conftest import make_input, write_input

SRC = Path(__file__).resolve().parents[5]


def test_cli_prints_one_json_result(fx: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("skfem")
    path = write_input(fx, make_input(fx, "slab", "slab_model.toml"))
    assert cli.main(["field.fem", "--input", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PASS"
    assert set(out) == {"value", "unit", "status", "evidence", "reason"}


def test_cli_usage_errors(fx: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["field.other", "--input", "x"]) == 2
    assert cli.main(["field.fem", "--input", str(fx / "nope.json")]) == 2
    bad = fx / "list.json"
    bad.write_text("[1]", encoding="utf-8")
    assert cli.main(["field.fem", "--input", str(bad)]) == 2
    assert "unknown check" in capsys.readouterr().err


def test_module_entry_runs(fx: Path) -> None:
    path = write_input(fx, {"case": "missing.toml"})
    done = subprocess.run(
        [sys.executable, "-m", "c5t.verification.packs.field", "field.fem", "--input", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env={"PYTHONPATH": str(SRC)},
    )
    assert done.returncode == 0
    assert json.loads(done.stdout)["status"] == "FAIL"


@pytest.mark.parametrize(
    "data",
    [
        {"case": "slab.toml"},
        {
            "case": "slab.toml",
            "model": "slab_model.toml",
            "criteria": "criteria.toml",
            "locks": [1],
        },
        {"case": 3},
    ],
)
def test_bad_input_is_fail(fx: Path, data: dict) -> None:
    result = CHECKS["field.fem"](data, fx)
    assert result.status is Status.FAIL
    assert result.reason.startswith("input error")


def _hide_skfem(monkeypatch: pytest.MonkeyPatch) -> None:
    real = builtins.__import__

    def fake(name: str, *args: object, **kwargs: object) -> object:
        if name == "skfem" or name.startswith("skfem."):
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake)


@pytest.mark.parametrize(("optional", "status"), [(True, Status.SKIPPED), (False, Status.FAIL)])
def test_missing_scikit_fem(
    fx: Path, monkeypatch: pytest.MonkeyPatch, optional: bool, status: Status
) -> None:
    _hide_skfem(monkeypatch)
    data = make_input(fx, "slab", "slab_model.toml") | {"optional": optional}
    result = CHECKS["field.fem"](data, fx)
    assert result.status is status
    assert result.reason.startswith("tool_missing")
