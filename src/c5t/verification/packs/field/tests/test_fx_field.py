"""The FX-FIELD bench: both cases PASS with convergence in the receipt, coarse mesh is
INDETERMINATE, and each mutant is FAIL."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.verification.packs.field.checks import CHECKS
from c5t.verification.packs.field.result import Status
from c5t.verification.packs.field.tests.conftest import make_input

pytest.importorskip("skfem")
CHECK = CHECKS["field.fem"]


@pytest.mark.parametrize("case", ["slab", "coax", "wire"])
def test_case_passes_with_convergence_in_receipt(fx: Path, case: str) -> None:
    result = CHECK(make_input(fx, case, f"{case}_model.toml"), fx)
    assert result.status is Status.PASS, result.reason
    rows = result.evidence["convergence"]
    assert [r["level"] for r in rows] == [4, 8, 16, 32]
    assert all(r["order"] == pytest.approx(2.0, abs=0.05) for r in rows[1:])
    assert result.evidence["mesh_sha256"].startswith("sha256:")
    assert result.evidence["solver_sha256"].startswith("sha256:")
    assert result.evidence["solver"]["element"] == "P1"
    assert set(result.evidence["reference"]) == {f"{case}.toml", "criteria.toml"}
    assert result.to_dict()["status"] == "PASS"


def test_same_model_gives_same_hashes(fx: Path) -> None:
    first = CHECK(make_input(fx, "slab", "slab_model.toml"), fx).evidence
    again = CHECK(make_input(fx, "slab", "slab_model.toml"), fx).evidence
    for key in ("mesh_sha256", "solver_sha256", "model_sha256"):
        assert first[key] == again[key]


def test_coarse_mesh_is_indeterminate(fx: Path) -> None:
    result = CHECK(make_input(fx, "slab", "slab_coarse.toml"), fx)
    assert result.status is Status.INDETERMINATE
    assert "too coarse" in result.reason


def test_swapped_boundary_mutant_fails(fx: Path) -> None:
    result = CHECK(make_input(fx, "slab", "mutants/slab_swapped.toml"), fx)
    assert result.status is Status.FAIL
    assert "stops shrinking" in result.reason


def test_wrong_permittivity_mutant_fails_on_balance(fx: Path) -> None:
    result = CHECK(make_input(fx, "coax", "mutants/coax_wrong_eps.toml"), fx)
    assert result.status is Status.FAIL
    assert "balance" in result.reason


def test_unlocked_case_is_indeterminate(fx: Path) -> None:
    result = CHECK(make_input(fx, "slab", "slab_model.toml", lock=False), fx)
    assert result.status is Status.INDETERMINATE
    assert "not locked" in result.reason


def test_changed_criteria_fails(fx: Path) -> None:
    data = make_input(fx, "slab", "slab_model.toml")
    crit = fx / "criteria.toml"
    crit.write_text(crit.read_text("utf-8").replace("5e-4", "5e-1"), encoding="utf-8")
    result = CHECK(data, fx)
    assert result.status is Status.FAIL
    assert "changed since it was locked" in result.reason


def test_too_few_levels_is_indeterminate(fx: Path) -> None:
    model = fx / "two.toml"
    model.write_text(
        (fx / "slab_model.toml").read_text("utf-8").replace("[4, 8, 16, 32]", "[16, 32]"),
        encoding="utf-8",
    )
    result = CHECK(make_input(fx, "slab", "two.toml"), fx)
    assert result.status is Status.INDETERMINATE
    assert "needs 3 mesh levels" in result.reason


def test_model_for_other_case_fails(fx: Path) -> None:
    result = CHECK(make_input(fx, "slab", "coax_model.toml"), fx)
    assert result.status is Status.FAIL
    assert "other boundaries" in result.reason


def test_wire_from_the_diameter_fails(fx: Path) -> None:
    result = CHECK(make_input(fx, "wire", "mutants/wire_diameter.toml"), fx)
    assert result.status is Status.FAIL
    assert "stops shrinking" in result.reason


def test_wire_balance_is_amperes_law(fx: Path) -> None:
    result = CHECK(make_input(fx, "wire", "wire_model.toml"), fx)
    outer = result.evidence["balance"]["outer"]
    assert outer["expected"] == pytest.approx(-25.0)
    assert outer["got"] == pytest.approx(-25.0, rel=1e-3)
