"""Every cloud pack through c5t-check gives the same verdict as its own command line.

Each case runs the pack's own command and c5t-check on the same practice input and compares
status, value, unit and reason, then checks the exit code c5t-check gave for that status. Cases
run side by side. A pack that can't even start (its libraries missing at import) must give
"no verdict" through c5t-check (exit 3), so nothing here is skipped for a missing tool.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from c5t.verification.checkrun import table

EXIT = {"PASS": 0, "FAIL": 1}
# (check id, fixture file under the pack's fixtures folder, or None for "{}" on stdin)
CASES = [
    ("control.options", "fx_2nd/options.json"),
    ("data.hash", "fx_data/input.json"),
    ("data.limits", "fx_data/input.json"),
    ("data.residual", "fx_data/input.json"),
    ("data.schema", "fx_data/input-unlocked.json"),
    ("ecvt.units", "fx_ecvt/inputs/units.json"),
    ("ecvt.equations", "fx_ecvt/inputs/equations.json"),
    ("ecvt.reengage", "fx_ecvt/inputs/reengage.json"),
    ("ecvt.seeds", "fx_ecvt/inputs/seeds.json"),
    ("field.fem", "fx_field/slab_input.json"),
    ("field.ccx_beam", "fx_ccx/beam.json"),
    ("writing.numbers", "fx_write/input.json"),
    ("writing.markers", "fx_write/input.json"),
    ("writing.equations", "fx_write/input-unlocked.json"),
    ("reason.requirements", "ecvt_reengage/inputs/conflict.json"),
    ("reason.rules", "ecvt_reengage/inputs/rules.json"),
    ("optimization.morris", None),
    ("sense.units", "fx_sense/units.json"),
    ("sense.balance", "fx_sense/balance.json"),
    ("sense.limits", "fx_sense/limits.json"),
    ("model.reference", None),
    ("model.energy_balance", None),
    ("model.requirements", None),
    ("model.units", None),
    ("firmware.board", None),
    ("circuit.spice_meas", None),
]


def _fixtures(module: str) -> Path:
    spec = importlib.util.find_spec(module)
    assert spec is not None and spec.origin, module
    here = Path(spec.origin).parent
    return here / "fixtures" if (here / "fixtures").is_dir() else here.parents[1] / "fixtures"


def _copy(module: str, rel: str, scratch: Path) -> Path:
    """The case's fixture folder copied to scratch, so a check that writes receipts or outputs
    next to its input never changes the practice data kept in the repo."""
    top = Path(rel).parts[0]
    dest = scratch / module / top
    if not dest.exists():
        shutil.copytree(_fixtures(module) / top, dest, ignore=shutil.ignore_patterns("__pycache__"))
    return scratch / module / rel


def _one(case: tuple[str, str | None], scratch: Path) -> dict:
    check_id, rel = case
    module, before = table.command(check_id)
    argv = [check_id, "--input", "-" if rel is None else str(_copy(module, rel, scratch))]
    stdin = b"{}" if rel is None else b""
    direct = subprocess.run(
        [sys.executable, "-m", module, *before, *argv], input=stdin, capture_output=True
    )
    routed = subprocess.run(
        [sys.executable, "-m", "c5t.verification.checkrun", *argv], input=stdin, capture_output=True
    )
    return {"id": check_id, "direct": direct, "routed": routed}


@pytest.fixture(scope="module")
def runs(tmp_path_factory) -> list[dict]:
    scratch = tmp_path_factory.mktemp("packs")
    for check_id, rel in CASES:  # copy first, one at a time; the runs then go in parallel
        if rel is not None:
            _copy(table.command(check_id)[0], rel, scratch)
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(lambda case: _one(case, scratch), CASES))


def test_every_case_has_a_known_id() -> None:
    assert all(table.command(check_id) for check_id, _ in CASES)


@pytest.mark.parametrize("index", range(len(CASES)), ids=[c[0] for c in CASES])
def test_same_verdict_and_exit_code(runs, index) -> None:
    run = runs[index]
    if run["direct"].returncode != 0:  # the pack crashed: c5t-check says no verdict, never PASS
        assert run["routed"].returncode == 3, run["routed"].stderr.decode()
        return
    mine = json.loads(run["direct"].stdout)
    theirs = json.loads(run["routed"].stdout)
    keys = ("status", "value", "unit", "reason")
    assert {k: theirs.get(k) for k in keys} == {k: mine.get(k) for k in keys}
    assert run["routed"].returncode == EXIT.get(mine["status"], 3)
