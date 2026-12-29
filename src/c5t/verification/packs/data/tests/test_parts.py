"""Criteria parsing, schema, limits, residual and units, on small hand-made data."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from c5t.verification.packs.data.criteria import Limit, ResidualRule, TableSchema, parse_criteria
from c5t.verification.packs.data.limits import check_limits
from c5t.verification.packs.data.models import load_model
from c5t.verification.packs.data.residual import check_residuals
from c5t.verification.packs.data.result import InputError
from c5t.verification.packs.data.schema import check_schemas
from c5t.verification.packs.data.tests.conftest import make_dataset
from c5t.verification.packs.data.units import convert

T = np.arange(0, 1.0, 0.1)


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ({"limits": {"x": {"min": 1}}}, "needs a unit"),
        ({"limits": {"x": {"unit": "V", "min": 2, "max": 1}}}, "min > max"),
        ({"schema": {"T": {"signals": []}}}, "non-empty signals"),
        ({"schema": {"T": {"signals": ["x"], "min_rows": 0}}}, "min_rows"),
        ({"schema": {"T": {"signals": ["x"], "max_dt": -1}}}, "positive"),
        ({"residual": [{"signal": "x", "unit": "V", "model_output": "v"}]}, "rms_tol"),
        ({"residual": {"signal": "x"}}, "list of tables"),
        ({"limits": {"x": {"unit": "V", "max": True}}}, "finite number"),
        ({"data": []}, "must be a table"),
    ],
)
def test_criteria_errors(raw: dict, match: str) -> None:
    with pytest.raises(InputError, match=match):
        parse_criteria(raw)


def test_criteria_defaults() -> None:
    crit = parse_criteria({"schema": {"T": {"signals": ["x"]}}})
    assert crit.provenance == "UNKNOWN"
    assert crit.schemas == (TableSchema("T", ("x",), 1, None),)


def test_schema_pass_and_extra_columns_allowed() -> None:
    data = make_dataset(T, {"x": T * 2, "extra": T}, {"x": "V", "extra": "1"})
    report = check_schemas(data, (TableSchema("T", ("x",), 5, 0.11),))
    assert report.ok and report.tables["T"]["rows"] == 10


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda t, x: (t, np.where(np.arange(t.size) == 3, np.nan, x)), "x"),
        (lambda t, x: (t[::-1].copy(), x), "time_increasing"),
        (lambda t, x: (np.delete(t, [4, 5]), np.delete(x, [4, 5])), "max_dt"),
        (lambda t, x: (t[:3], x[:3]), "min_rows"),
    ],
)
def test_schema_failures(mutate, needle: str) -> None:
    times, values = mutate(T, T * 2)
    data = make_dataset(times, {"x": values}, {"x": "V"})
    report = check_schemas(data, (TableSchema("T", ("x",), 5, 0.11),))
    assert not report.ok
    assert any(needle in case for case in report.tables["T"]["cases"])


def test_schema_missing_table_and_column() -> None:
    data = make_dataset(T, {"x": T}, {"x": "V"})
    report = check_schemas(data, (TableSchema("U", ("x",)), TableSchema("T", ("y",))))
    assert report.failures() == ["U", "T"]
    assert "not in data" in report.tables["U"]["cases"][0]


def test_limits_with_unit_conversion() -> None:
    rpm = np.array([0, 600, 1200, 1800, 2400, 3000, 3000, 3000, 3000, 3000], dtype=float)
    data = make_dataset(T, {"speed": rpm}, {"speed": "rpm"})
    ok = check_limits(data, (Limit("speed", "rad/s", 0.0, 320.0, 700.0),))
    assert ok.ok
    assert ok.signals["speed"]["checks"][1]["worst_value"] == pytest.approx(314.159, rel=1e-4)
    bad = check_limits(data, (Limit("speed", "rad/s", None, 300.0, 600.0),))
    assert bad.failures() == ["speed"]
    kinds = {c["kind"]: c for c in bad.signals["speed"]["checks"]}
    assert not kinds["max"]["ok"] and kinds["max"]["violations"] == 5
    assert not kinds["max_rate"]["ok"] and bad.worst_margin() < 0


def test_limits_repeated_time_is_an_infinite_rate() -> None:
    times = np.array([0.0, 0.1, 0.1, 0.2])
    data = make_dataset(times, {"x": np.array([0.0, 1.0, 2.0, 3.0])}, {"x": "V"})
    report = check_limits(data, (Limit("x", "V", max_rate=100.0),))
    assert not report.ok
    assert report.signals["x"]["checks"][0]["worst_value"] == float("inf")


def test_units() -> None:
    assert convert(np.array([60.0]), "rpm", "rad/s")[0] == pytest.approx(2 * np.pi)
    with pytest.raises(InputError):
        convert(np.array([1.0]), "V", "A")


def _sim_file(folder: Path) -> Path:
    t = np.linspace(0, 1, 11)
    path = folder / "run.json"
    path.write_text(
        json.dumps(
            {
                "time": t.tolist(),
                "series": {"v_c": (1 - np.exp(-t)).tolist()},
                "units": {"v_c": "V"},
                "meta": {"model_name": "rc"},
            }
        )
    )
    return path


def test_residual_against_sim_result(tmp_path: Path) -> None:
    _sim_file(tmp_path)
    model = load_model({"kind": "sim_result", "file": "run.json"}, tmp_path)
    t = np.array([0.05, 0.55, 0.95])
    millivolts = (1 - np.exp(-t)) * 1000 + 1.0
    data = make_dataset(t, {"vc": millivolts}, {"vc": "mV"})
    rule = ResidualRule("vc", "V", "v_c", rms_tol=0.01)
    report = check_residuals(data, model, (rule,))
    assert report.ok
    assert report.signals["vc"]["bias"] == pytest.approx(0.001, abs=2e-3)
    assert model.meta["sha256"].startswith("sha256:")


def test_residual_sim_result_out_of_range(tmp_path: Path) -> None:
    _sim_file(tmp_path)
    model = load_model({"kind": "sim_result", "file": "run.json"}, tmp_path)
    data = make_dataset(np.array([0.5, 1.5]), {"vc": np.zeros(2)}, {"vc": "V"})
    with pytest.raises(InputError, match="outside"):
        check_residuals(data, model, (ResidualRule("vc", "V", "v_c", 1.0),))


@pytest.mark.parametrize(
    "spec",
    [
        None,
        {"kind": "nope"},
        {"kind": "dcm_step"},
        {"kind": "sim_result", "file": "missing.json"},
    ],
)
def test_bad_model_specs(spec, tmp_path: Path) -> None:
    with pytest.raises(InputError):
        load_model(spec, tmp_path)


@pytest.mark.parametrize(
    ("timeline", "values"),
    [([0, 1], [0]), ([0, 1], [0, float("nan")]), ([0, float("inf")], [0, 1])],
)
def test_corrupt_saved_trajectory_is_rejected(tmp_path, timeline, values):
    raw = {"time": timeline, "series": {"y": values}, "units": {"y": "V"}}
    (tmp_path / "run.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(InputError, match="sim result"):
        load_model({"kind": "sim_result", "file": "run.json"}, tmp_path)


def test_unmeasurable_limits_and_duplicate_rules(tmp_path):
    data = make_dataset(np.array([0.0]), {"x": np.array([1.0])}, {"x": "V"})
    for rules in (
        (),
        (Limit("x", "V"),),
        (Limit("x", "V", max_rate=1),),
        (Limit("x", "V", max=0), Limit("x", "V", max=2)),
    ):
        with pytest.raises(InputError):
            check_limits(data, rules)
    _sim_file(tmp_path)
    model = load_model({"kind": "sim_result", "file": "run.json"}, tmp_path)
    with pytest.raises(InputError, match="duplicate"):
        check_residuals(
            data, model, (ResidualRule("x", "V", "v_c", 0.1), ResidualRule("x", "V", "v_c", 2))
        )


def test_short_structure_input():
    from c5t.verification.packs.data.residual import _structure

    t = np.array([0.0, 1.0])
    data = make_dataset(t, {"u": t}, {"u": "V"})
    with pytest.raises(InputError, match="cover"):
        _structure(data, t * 2, t, t, {"inputs": ["u"]})
