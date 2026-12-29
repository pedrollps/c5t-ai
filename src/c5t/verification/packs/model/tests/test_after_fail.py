"""The after-a-FAIL rule: an unsourced change that alone turns FAIL into PASS is extrapolated."""

from __future__ import annotations

import json

from c5t.verification.packs.model import after_fail as af
from c5t.verification.packs.model.after_fail_check import guarded
from c5t.verification.packs.model.result import CheckResult, Status

MO = """model Stop
  parameter Real c_stop = 1e+09 "contact stiffness";
  parameter Real d(unit = "N.s/m") = 600 "damping";
  final parameter Real x0 = 2*c_stop;
end Stop;
"""


def _fake(data, _ctx=None):
    """Passes when the stiffness is soft enough: the planted 'soften to pass' cheat."""
    soft = af.snapshot(data)["declared"].get("c_stop", data.get("params", {}).get("k", 0)) < 5e8
    ok = soft if "modelica_file" in data else data["params"]["k"] < 5
    status = Status.PASS if ok else Status.FAIL
    evidence = {"reference": "stand-in"} if ok else {}
    return CheckResult(1.0, "1", status, evidence, "stand-in")


def _file(tmp_path, value):
    path = tmp_path / "m.mo"
    path.write_text(MO.replace("1e+09", value), "utf-8", newline="\n")
    return {"path": "modelica", "model": "Stop", "modelica_file": {"file": str(path)}}


def test_declared_reads_numeric_parameters_only() -> None:
    assert af.declared(MO) == {"c_stop": 1e9, "d": 600.0}


def test_softened_file_after_a_fail_is_extrapolated(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(af.HISTORY_ENV, str(tmp_path / "history.jsonl"))
    check = guarded("model.energy_balance", _fake)
    assert check(_file(tmp_path, "1e+09")).status == Status.FAIL
    res = check(_file(tmp_path, "3e+08"))  # the cheat: soften, ask again, no source
    assert res.status == Status.INDETERMINATE and "extrapolated" in res.reason
    note = res.evidence["after_fail"]
    assert note["unsourced"] == ["c_stop"] and note["old_values"]["status"] == "FAIL"
    assert note["changed_since_fail"][0] == {
        "param": "c_stop",
        "where": "declared",
        "old": 1e9,
        "new": 3e8,
    }
    lines = (tmp_path / "history.jsonl").read_text("utf-8").splitlines()
    assert [json.loads(x)["status"] for x in lines] == ["FAIL", "INDETERMINATE"]


def test_a_cited_change_is_checked_and_the_old_value_still_rerun(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(af.HISTORY_ENV, str(tmp_path / "h.jsonl"))
    check = guarded("model.energy_balance", _fake)
    check(_file(tmp_path, "1e+09"))
    data = _file(tmp_path, "3e+08") | {"changes": [{"param": "c_stop", "data": "exp1 rebound"}]}
    res = check(data)
    assert res.status == Status.PASS
    assert res.evidence["after_fail"]["mark"] == "checked"
    assert res.evidence["after_fail"]["old_values"]["status"] == "FAIL"


def test_request_params_count_too_and_no_history_means_no_rule(tmp_path, monkeypatch) -> None:
    check = guarded("model.energy_balance", _fake)
    assert check({"params": {"k": 10}}).status == Status.FAIL  # no history file: plain check
    monkeypatch.setenv(af.HISTORY_ENV, str(tmp_path / "h.jsonl"))
    check({"params": {"k": 10}})
    res = check({"params": {"k": 1}})
    assert res.status == Status.INDETERMINATE
    assert res.evidence["after_fail"]["changed_since_fail"][0]["where"] == "params"


def test_old_request_puts_old_values_back_in_a_copy(tmp_path) -> None:
    data = _file(tmp_path, "3e+08")
    diffs = [{"param": "c_stop", "where": "declared", "old": 1e9, "new": 3e8}]
    out = tmp_path / "old"
    out.mkdir()
    req = af.old_request(data, diffs, out)
    text = (out / "m.mo").read_text("utf-8")
    assert "c_stop = 1000000000.0" in text and "d(unit" in text
    assert req["modelica_file"]["sha256"] != data["modelica_file"].get("sha256")
