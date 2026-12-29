"""The owner's re-engage example runs through the plan stage chat end to end on practice data."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "examples" / "reengage" / "walkthrough.py"


def test_the_walkthrough_ends_with_re_engage_not_met(tmp_path: Path) -> None:
    for need in ("pint", "pandas", "scipy"):
        pytest.importorskip(need, reason="the packs' libraries are extras")
    spec = importlib.util.spec_from_file_location("walkthrough", HERE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for pack, _folder in module.PACKS.values():
        if importlib.util.find_spec(pack) is None:
            pytest.skip(f"{pack} is not on the path")
    verdict = module.walk(tmp_path / "run")
    statuses = {row["id"]: row["status"] for row in verdict["judged"]}
    assert statuses == {
        "R-MODEL-DATA": "PASS",
        "R-REENGAGE": "FAIL",
        "R-SEEDS": "PASS",
        "R-SIM-REF": "PASS",
    }
    assert verdict["met"] is False
