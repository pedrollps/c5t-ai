"""Status rules, readers and the result guard."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.packs.data import sources
from c5t.verification.packs.data.checks import CHECKS
from c5t.verification.packs.data.dataset import TIME
from c5t.verification.packs.data.hashing import tables_hash
from c5t.verification.packs.data.result import CheckResult, Status, ToolMissingError, json_safe
from c5t.verification.packs.data.tests.conftest import FIXTURE, load_input


def _run(check: str, data: dict, base: Path = FIXTURE) -> dict:
    return CHECKS[check](data, base).to_dict()


def test_result_refuses_pass_without_reference() -> None:
    with pytest.raises(ValueError, match="locked reference"):
        CheckResult(1.0, "1", Status.PASS, {}, "looks fine")
    with pytest.raises(ValueError, match="SKIPPED"):
        CheckResult(None, "", Status.SKIPPED, {}, "felt like it")
    with pytest.raises(ValueError, match="reason"):
        CheckResult(None, "", Status.FAIL, {}, "")


def test_json_safe() -> None:
    assert json_safe({"a": [float("inf"), float("-inf"), float("nan"), 1.0]}) == {
        "a": ["inf", "-inf", "nan", 1.0]
    }


@pytest.mark.parametrize("check", sorted(CHECKS))
def test_missing_tool(check: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(_module: str, dist: str) -> None:
        raise ToolMissingError(f"tool_missing: {dist}")

    monkeypatch.setattr(sources, "import_tool", gone)
    data = load_input(FIXTURE, "input.json")
    hard = _run(check, data)
    soft = _run(check, data | {"optional": True})
    if check == "data.hash":  # file hashes need no library; only the content hash is lost
        assert hard["status"] == "PASS"
        assert "tool_missing" in hard["evidence"]["decode_error"]
        return
    assert (hard["status"], soft["status"]) == ("FAIL", "SKIPPED")
    assert soft["reason"] == "tool_missing: python-can"


@pytest.mark.parametrize(
    ("change", "needle"),
    [
        ({"data": "motor.log"}, "data must be an object"),
        ({"data": {"format": "mdf", "log": "motor.log"}}, "unknown data.format"),
        ({"data": {"format": "can", "log": "nope.log", "dbc": "motor.dbc"}}, "file not found"),
        ({"criteria": None}, "criteria must be a file path"),
        ({"locks": {"motor.log": 3}}, "locks must map"),
        ({"model": {"kind": "dcm_step", "params": {"V": 1}}}, "missing"),
    ],
)
def test_bad_input_is_fail(change: dict, needle: str) -> None:
    result = _run("data.residual", load_input(FIXTURE, "input.json") | change)
    assert result["status"] == "FAIL"
    assert needle in result["reason"]


def test_bad_dbc_and_log(tmp_path: Path) -> None:
    (tmp_path / "bad.dbc").write_text("this is not a dbc")
    (tmp_path / "motor.log").write_bytes((FIXTURE / "motor.log").read_bytes())
    data = {"data": {"log": "motor.log", "dbc": "bad.dbc"}, "criteria": "x"}
    result = _run("data.hash", data, tmp_path)
    assert result["status"] == "INDETERMINATE"
    assert "cannot read DBC" in result["evidence"]["decode_error"]


def test_unknown_ids_and_short_frames_are_counted(tmp_path: Path) -> None:
    lines = (FIXTURE / "motor.log").read_text("utf-8").splitlines()
    lines += ["(0.600000) can0 7FF#00 R", "(0.601000) can0 101#00 R"]
    (tmp_path / "motor.log").write_text("\n".join(lines) + "\n")
    (tmp_path / "motor.dbc").write_bytes((FIXTURE / "motor.dbc").read_bytes())
    data = sources.load({"log": "motor.log", "dbc": "motor.dbc"}, tmp_path)
    assert data.notes == {"frames": 552, "unknown_ids": 1, "bad_frames": 1}


def _write_csv(folder: Path) -> dict:
    data = sources.load(load_input(FIXTURE, "input.json")["data"], FIXTURE)
    frame = data.tables["MOTOR_STATUS"]
    frame.rename(columns={TIME: "t"}).to_csv(folder / "motor.csv", index=False)
    return {
        "format": "csv",
        "csv": "motor.csv",
        "table": "MOTOR_STATUS",
        "time_column": "t",
        "units": {"speed": "rpm", "current": "A", "counter": "1"},
    }


def test_csv_source_gives_the_same_values(tmp_path: Path) -> None:
    spec = _write_csv(tmp_path)
    csv = sources.load(spec, tmp_path)
    dbc = sources.load(load_input(FIXTURE, "input.json")["data"], FIXTURE)
    assert tables_hash(csv.tables) == tables_hash({"MOTOR_STATUS": dbc.tables["MOTOR_STATUS"]})


def test_csv_limits_check(tmp_path: Path) -> None:
    spec = _write_csv(tmp_path)
    (tmp_path / "criteria.toml").write_text(
        '[limits.speed]\nunit = "rad/s"\nmin = -10.0\nmax = 400.0\n'
    )
    result = _run("data.limits", {"data": spec, "criteria": "criteria.toml"}, tmp_path)
    assert result["status"] == "INDETERMINATE"
    assert result["evidence"]["data"]["source"] == "csv"


@pytest.mark.parametrize(
    ("spec", "needle"),
    [
        ({"format": "csv", "csv": "motor.csv"}, "data.units"),
        (
            {"format": "csv", "csv": "motor.csv", "units": {"speed": "rpm"}, "time_column": "x"},
            "no time column",
        ),
        (
            {"format": "csv", "csv": "motor.csv", "units": {"nope": "rpm"}, "time_column": "t"},
            "lacks signals",
        ),
    ],
)
def test_csv_errors(spec: dict, needle: str, tmp_path: Path) -> None:
    _write_csv(tmp_path)
    with pytest.raises(sources.InputError, match=needle):
        sources.load(spec, tmp_path)


@pytest.mark.parametrize(
    ("change", "needle"),
    [
        ({"node_id": 0}, "node_id"),
        ({"node_id": True}, "node_id"),
        ({"tables": []}, "must be objects"),
        ({"eds": "motor.dbc"}, "no enabled TPDO|cannot read EDS"),
    ],
)
def test_canopen_errors(change: dict, needle: str) -> None:
    spec = load_input(FIXTURE, "input-canopen.json")["data"] | change
    with pytest.raises(sources.InputError, match=needle):
        sources.load(spec, FIXTURE)


def test_canopen_unit_override() -> None:
    spec = load_input(FIXTURE, "input-canopen.json")["data"] | {"units": {"speed": "rad/s"}}
    assert sources.load(spec, FIXTURE).units["speed"] == "rad/s"


def test_base_dir_is_relative_to_the_input_folder() -> None:
    data = load_input(FIXTURE, "mutants/params-10pct.json")
    assert data["base_dir"] == ".."
    assert _run("data.schema", data, FIXTURE / "mutants")["status"] == "PASS"


def test_evidence_is_plain_json() -> None:
    for check in CHECKS:
        json.dumps(_run(check, load_input(FIXTURE, "input.json")), allow_nan=False)


def test_a_patterned_residual_inside_tolerance_is_not_a_pass() -> None:
    data = load_input(FIXTURE, "input.json") | {"structure": {"inputs": ["voltage"]}}
    assert _run("data.residual", data)["status"] == "PASS"  # the right model stays PASS
    model = json.loads(json.dumps(data["model"]))
    model["params"]["L"] = 0.006  # 20 % more inductance: inside tolerance, wrong shape
    marked = _run("data.residual", data | {"model": model})
    assert marked["status"] == "INDETERMINATE"
    assert "model structure suspect" in marked["reason"]
    assert marked["evidence"]["signals"]["speed"]["structure"]["suspect"]


@pytest.mark.parametrize(
    ("shape", "needle"),
    [
        ("current", "structure must be an object"),
        ({"inputs": []}, "at least one input"),
        ({"inputs": ["voltage"], "noise_window_s": [0, 0.0001]}, "fewer than 20"),
    ],
)
def test_bad_structure_input_is_fail(shape: object, needle: str) -> None:
    data = load_input(FIXTURE, "input.json") | {"structure": shape}
    result = _run("data.residual", data)
    assert result["status"] == "FAIL" and needle in result["reason"]
