"""A missing library gives SKIPPED or FAIL tool_missing, never a crash, never PASS."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from c5t.verification.packs.data import units
from c5t.verification.packs.data.checks import CHECKS
from c5t.verification.packs.data.cli import CHECK_IDS
from c5t.verification.packs.data.result import ToolMissingError
from c5t.verification.packs.data.tests.conftest import FIXTURE, load_input

SRC = Path(__file__).resolve().parents[5]
# Pint is only needed where the criteria's unit differs from the data's (rpm to rad/s).
WITHOUT_PINT = {"data.hash": "PASS", "data.schema": "PASS"}


@pytest.fixture
def no_pint(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(sys.modules, "pint", None)  # makes "import pint" raise ImportError
    units.registry.cache_clear()
    yield
    units.registry.cache_clear()


def test_cli_ids_match_the_checks() -> None:
    assert set(CHECK_IDS) == set(CHECKS)


@pytest.mark.usefixtures("no_pint")
@pytest.mark.parametrize("check", sorted(CHECKS))
def test_without_pint(check: str) -> None:
    data = load_input(FIXTURE, "input.json")
    hard = CHECKS[check](data, FIXTURE).to_dict()
    soft = CHECKS[check](data | {"optional": True}, FIXTURE).to_dict()
    if check in WITHOUT_PINT:
        assert hard["status"] == soft["status"] == WITHOUT_PINT[check]
        return
    assert (hard["status"], soft["status"]) == ("FAIL", "SKIPPED")
    assert hard["reason"] == soft["reason"] == "tool_missing: Pint"


@pytest.mark.usefixtures("no_pint")
def test_convert_same_unit_needs_no_pint() -> None:
    values = np.array([1.0, 2.0])
    assert units.convert(values, "V", "V") is values
    with pytest.raises(ToolMissingError, match="tool_missing: Pint"):
        units.convert(values, "rpm", "rad/s")


@pytest.mark.usefixtures("no_pint")
def test_limits_in_the_data_unit_run_without_pint(tmp_path: Path) -> None:
    times = np.arange(0, 1.0, 0.1)
    (tmp_path / "x.csv").write_text(
        "t,x\n" + "".join(f"{t:.1f},{v:.1f}\n" for t, v in zip(times, times * 2, strict=True))
    )
    (tmp_path / "c.toml").write_text('[limits.x]\nunit = "V"\nmin = 0.0\nmax = 5.0\n')
    data = {"data": {"csv": "x.csv", "time_column": "t", "units": {"x": "V"}}, "criteria": "c.toml"}
    result = CHECKS["data.limits"](data, tmp_path).to_dict()
    assert result["status"] == "INDETERMINATE"


def _cli_with_hidden(module: str, tmp_path: Path, check: str, optional: bool) -> dict:
    """Run the CLI in a new process with ``module`` replaced by one that raises ImportError."""
    hide = tmp_path / "hide"
    hide.mkdir(exist_ok=True)
    (hide / f"{module}.py").write_text(f"raise ImportError('hidden', name={module!r})\n")
    data = load_input(FIXTURE, "input.json") | {"optional": optional, "base_dir": str(FIXTURE)}
    path = tmp_path / "in.json"
    path.write_text(json.dumps(data))
    env = os.environ | {"PYTHONPATH": os.pathsep.join([str(hide), str(SRC)])}
    done = subprocess.run(  # noqa: S603 (fixed arguments, our own module)
        [sys.executable, "-m", "c5t.verification.packs.data.cli", check, "--input", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("check", ["data.hash", "data.residual"])
def test_cli_with_pint_hidden(check: str, tmp_path: Path) -> None:
    result = _cli_with_hidden("pint", tmp_path, check, optional=False)
    expected = "PASS" if check == "data.hash" else "FAIL"
    assert result["status"] == expected


@pytest.mark.parametrize(("optional", "status"), [(False, "FAIL"), (True, "SKIPPED")])
def test_cli_with_pandas_hidden(optional: bool, status: str, tmp_path: Path) -> None:
    result = _cli_with_hidden("pandas", tmp_path, "data.limits", optional)
    assert result == {
        "value": None,
        "unit": "",
        "status": status,
        "evidence": {},
        "reason": "tool_missing: pandas",
    }
