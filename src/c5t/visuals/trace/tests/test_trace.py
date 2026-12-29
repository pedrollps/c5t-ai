"""Worst point of a trace and its Rerun recording."""

import builtins
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import c5t.verification.packs.ecvt
from c5t.visuals.trace import cli, recording, worst


def _ecvt_trace() -> Path:
    """The eCVT practice trace, wherever the layout puts the pack's fixtures (staging or repo)."""
    here = Path(c5t.verification.packs.ecvt.__file__).resolve().parent
    for folder in (here, *here.parents):
        found = folder / "fixtures" / "fx_ecvt" / "out" / "trace.csv"
        if found.is_file():
            return found
    raise FileNotFoundError("eCVT fixture trace.csv")


ROWS = [
    {"t": "0.0", "cmd": "IDLE", "state": "OPEN", "temp": "20.0"},
    {"t": "0.1", "cmd": "GO", "state": "OPEN", "temp": "70.0"},
    {"t": "0.2", "cmd": "GO", "state": "OPEN", "temp": "95.5"},
    {"t": "0.4", "cmd": "GO", "state": "DONE", "temp": "60.0"},
]
RESPONSE = {
    "kind": "response",
    "trigger_column": "cmd",
    "trigger_value": "GO",
    "response_column": "state",
    "response_value": "DONE",
    "deadline_s": 0.2,
}


def test_limit_rule():
    found = worst.find(ROWS, {"kind": "limit", "signal": "temp", "max": 90.0})
    assert found.t == 0.2 and found.margin == pytest.approx(-5.5) and "outside" in found.label
    found = worst.find(ROWS, {"kind": "limit", "signal": "temp", "max": 100.0, "min": 10.0})
    assert found.margin == pytest.approx(4.5) and "inside" in found.label
    assert worst.find([], {"kind": "limit", "signal": "temp", "max": 1}).t is None


def test_response_rule():
    found = worst.find(ROWS, RESPONSE)
    assert found.t == 0.4 and found.margin == pytest.approx(-0.1) and "late" in found.label
    assert worst.find(ROWS, {**RESPONSE, "deadline_s": 0.5}).margin == pytest.approx(0.2)
    assert worst.find(ROWS, {**RESPONSE, "trigger_value": "NEVER"}).t is None
    with pytest.raises(ValueError, match="rule kind"):
        worst.find(ROWS, {"kind": "stl"})


@pytest.fixture
def files(tmp_path):
    trace = tmp_path / "run.csv"
    trace.write_text("t,cmd,state,temp\n" + "\n".join(",".join(r.values()) for r in ROWS) + "\n")
    rule = tmp_path / "rule.toml"
    rule.write_text("[rule]\n" + "\n".join(f"{k} = {json.dumps(v)}" for k, v in RESPONSE.items()))
    return trace, rule


def test_recording_reads_back(files, tmp_path, capsys):
    pytest.importorskip("rerun")
    trace, rule = files
    out = tmp_path / "run.rrd"
    assert cli.main(["worst", str(trace), "--rule", str(rule), "--rrd", str(out)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["columns"] == ["cmd", "state", "temp"] and out.stat().st_size > 0
    exe = shutil.which("rerun")
    if exe:
        dump = subprocess.run(
            [exe, "rrd", "print", str(out)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        ).stdout
        assert "/worst" in dump and "/trace/temp" in dump


def test_without_rerun(files, tmp_path, capsys, monkeypatch):
    real = builtins.__import__

    def no_rerun(name, *a, **k):
        if name == "rerun":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_rerun)
    trace, rule = files
    assert (
        cli.main(["worst", str(trace), "--rule", str(rule), "--rrd", str(tmp_path / "x.rrd")]) == 0
    )
    printed = json.loads(capsys.readouterr().out)
    assert printed["rrd"] is None and printed["t"] == 0.4


def test_bad_input(tmp_path, capsys):
    assert cli.main(["worst", str(tmp_path / "missing.csv"), "--rule", str(tmp_path / "r")]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_many_labels_are_not_plotted():
    rows = [{"t": str(i), "name": f"n{i}"} for i in range(10)]
    assert recording._numeric(rows, "name") is None


def test_from_result_ecvt_and_series(tmp_path, capsys):
    pytest.importorskip("rerun")
    ecvt = _ecvt_trace()
    rule = {
        "trigger_column": "drive_cmd",
        "trigger_value": "DRIVE",
        "response_column": "drive_state",
        "response_value": "ENGAGED",
        "deadline_s": 0.5,
    }
    result = tmp_path / "r.json"
    result.write_text(
        json.dumps({"status": "FAIL", "evidence": {"trace": str(ecvt), "rule": rule}})
    )
    assert cli.main(["from-result", str(result), "--rrd", str(tmp_path / "e.rrd")]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["t"] == 2.092 and "late" in printed["label"]
    assert printed["check_status"] == "FAIL"
    series = tmp_path / "s.csv"
    series.write_text("t,zeta=0.6,zeta=0.7\n0,0,0\n0.1,0.5,0.4\n0.2,1.1,1.0\n")
    result.write_text(json.dumps({"status": "PASS", "evidence": {"series": "s.csv"}}))
    assert cli.main(["from-result", str(result), "--rrd", str(tmp_path / "s.rrd")]) == 0
    assert json.loads(capsys.readouterr().out)["columns"] == ["zeta=0.6", "zeta=0.7"]
    result.write_text(json.dumps({"status": "PASS", "evidence": {}}))
    assert cli.main(["from-result", str(result), "--rrd", str(tmp_path / "x.rrd")]) == 2
