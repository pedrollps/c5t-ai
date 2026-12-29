"""Tests for the pieces without a solve: cases, file readers, criteria, convergence, locks."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from c5t.verification.packs.field import case_file, criteria, model_file
from c5t.verification.packs.field.coax import Coax
from c5t.verification.packs.field.convergence import converges, order, study
from c5t.verification.packs.field.result import CheckResult, InputError, Status, json_safe
from c5t.verification.packs.field.slab import Slab
from c5t.verification.packs.field.tests.conftest import FIXTURES
from c5t.verification.packs.field.wire import Wire

SLAB = Slab(length=0.1, height=0.02, k=50.0, q=1e6, t_left=300.0, t_right=350.0)


def test_slab_closed_form_meets_its_ends_and_balances() -> None:
    assert SLAB.exact(0.0, 0.0) == pytest.approx(300.0)
    assert SLAB.exact(0.1, 0.0) == pytest.approx(350.0)
    heat_out = -sum(SLAB.reactions().values())
    assert heat_out == pytest.approx(SLAB.q * SLAB.length * SLAB.height)
    assert SLAB.reactions() == pytest.approx({"left": -1500.0, "right": -500.0})


def test_coax_charge_matches_capacitance() -> None:
    coax = Coax(r_inner=1e-3, r_outer=4e-3, eps=1e-11, v_inner=10.0, v_outer=0.0)
    assert coax.capacitance() == pytest.approx(2 * math.pi * 1e-11 / math.log(4))
    assert coax.reactions()["inner"] == pytest.approx(-coax.reactions()["outer"])
    assert coax.exact(4e-3, 0.0) == pytest.approx(0.0)
    assert coax.exact(0.0, 1e-3) == pytest.approx(10.0)


@pytest.mark.parametrize(
    ("data", "word"),
    [
        ({"length": 0.1}, "needs numbers"),
        ({"length": -1, "height": 1, "k": 1, "q": 0, "t_left": 0, "t_right": 0}, "positive"),
    ],
)
def test_bad_slab(data: dict, word: str) -> None:
    with pytest.raises(InputError, match=word):
        Slab.from_dict(data)


def test_bad_coax() -> None:
    bad = {"r_inner": 2, "r_outer": 1, "eps": 1, "v_inner": 0, "v_outer": 0}
    with pytest.raises(InputError, match="r_inner < r_outer"):
        Coax.from_dict(bad)


def test_case_and_model_files_read() -> None:
    assert isinstance(case_file.load(FIXTURES / "slab.toml"), Slab)
    assert isinstance(case_file.load(FIXTURES / "coax.toml"), Coax)
    model = model_file.load(FIXTURES / "slab_model.toml")
    assert model.levels == (4, 8, 16, 32)
    assert model.values == {"left": 300.0, "right": 350.0}
    assert model.source == pytest.approx(1e6)


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ('[case]\nkind = "sphere"\n', "kind must be one of"),
        ("not toml = [", "case unreadable"),
    ],
)
def test_bad_case_file(tmp_path: Path, text: str, word: str) -> None:
    path = tmp_path / "c.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(InputError, match=word):
        case_file.load(path)


@pytest.mark.parametrize(
    ("levels", "extra", "word"),
    [
        ("[8, 4]", "", "coarse to fine"),
        ("[4, 8]", 'element = "P2"\n', "element"),
        ("[4, 8]", "", "positive"),
        ("[4, 8]", "", "must hold numbers"),
    ],
)
def test_bad_model_file(tmp_path: Path, levels: str, extra: str, word: str) -> None:
    material = {"positive": "c = 0.0", "must hold numbers": 'c = "x"'}.get(word, "c = 1.0")
    text = (
        f'[model]\ncase = "slab"\nlevels = {levels}\n{extra}'
        f"[model.values]\nleft = 1.0\n[model.material]\n{material}\n"
    )
    path = tmp_path / "m.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(InputError, match=word):
        model_file.load(path)


def test_criteria_hash_and_limits(tmp_path: Path) -> None:
    crit = criteria.load(FIXTURES / "criteria.toml")
    assert crit.min_levels == 3
    assert crit.sha256.startswith("sha256:")
    bad = tmp_path / "c.toml"
    bad.write_text(
        "[criteria]\nmax_rel_error = 1\nmin_order = 1\nmin_levels = 2\nmax_balance = 1\n",
        encoding="utf-8",
    )
    with pytest.raises(InputError, match="at least 3"):
        criteria.load(bad)
    with pytest.raises(InputError, match="unreadable"):
        criteria.load(tmp_path / "missing.toml")


def test_orders_and_convergence() -> None:
    found = study((4, 8, 16), (1.6e-3, 4e-4, 1e-4))
    assert found.orders == pytest.approx((2.0, 2.0))
    assert converges(found, 1.8)
    flat = study((4, 8, 16), (0.08, 0.08, 0.08))
    assert not converges(flat, 1.8)
    assert order(0.0, 0.0, 4, 8) is None
    assert converges(study((4, 8), (0.0, 0.0)), 1.8)  # exact on every mesh
    assert found.rows()[0] == {"level": 4, "rel_l2": 1.6e-3, "order": None}
    with pytest.raises(ValueError, match="one error per level"):
        study((4,), ())


def test_result_rules() -> None:
    with pytest.raises(ValueError, match="reason"):
        CheckResult(1.0, "1", Status.FAIL, {}, "")
    with pytest.raises(ValueError, match="reference"):
        CheckResult(1.0, "1", Status.PASS, {}, "ok")
    with pytest.raises(ValueError, match="SKIPPED"):
        CheckResult(None, "", Status.SKIPPED, {}, "bored")
    assert json_safe({"a": [float("nan"), 1.0]}) == {"a": [None, 1.0]}


def test_wire_closed_form_is_continuous_at_the_edge() -> None:
    wire = Wire(r_wire=2e-3, r_outer=1e-2, current=25.0, mu=4e-7 * math.pi)
    assert wire.density == pytest.approx(25.0 / (math.pi * 4e-6))
    edge_in, edge_out = wire.exact(2e-3 * (1 - 1e-9), 0.0), wire.exact(2e-3 * (1 + 1e-9), 0.0)
    assert edge_in == pytest.approx(edge_out, rel=1e-6)
    assert wire.exact(1e-2, 0.0) == pytest.approx(0.0, abs=1e-15)
    assert wire.reactions() == {"outer": -25.0}
    assert wire.material()["c"] == pytest.approx(1 / (4e-7 * math.pi))
    assert isinstance(case_file.load(FIXTURES / "wire.toml"), Wire)


def test_bad_wire() -> None:
    with pytest.raises(InputError, match="r_wire < r_outer"):
        Wire.from_dict({"r_wire": 2, "r_outer": 1, "current": 1, "mu": 1})
    with pytest.raises(InputError, match="needs numbers"):
        Wire.from_dict({"r_wire": 1})
