"""Decision options: each simulated, checked by a second method, and never picked by the check."""

import json
import shutil
from pathlib import Path

import pytest

from c5t.verification.packs.control.options import cli, closed_form, simulate
from c5t.verification.packs.control.options.checks import CHECKS
from c5t.verification.packs.control.options.result import Status, ToolMissingError

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "fx_2nd"


@pytest.fixture
def fx(tmp_path):
    dest = tmp_path / "fx_2nd"
    shutil.copytree(FIXTURE, dest)
    return dest


def _run(fx, name="options.json", **change):
    data = json.loads((fx / name).read_text("utf-8"))
    data.update(change)
    return CHECKS["control.options"](data, fx)


def test_which_zeta_meets_overshoot_5_percent(fx):
    result = _run(fx)
    assert result.status is Status.PASS and result.value == 3
    rows = {r["option"]: r for r in result.evidence["options"]}
    assert not rows[0.69]["meets"] and rows[0.7]["meets"]
    assert rows[0.69]["overshoot_pct"] == pytest.approx(5.004, abs=0.01)
    assert "the choice is the owner's" in result.reason


def test_closed_form():
    assert closed_form.zeta_for_overshoot(5.0) == pytest.approx(0.690, abs=1e-3)
    assert closed_form.overshoot_pct(1.5) == 0.0
    assert closed_form.unity_feedback_final(4.0, 1.0) == pytest.approx(0.8)


def test_no_option_meets(fx):
    req = fx / "requirements.toml"
    req.write_text(req.read_text("utf-8").replace("max = 1.0", "max = 0.1"))
    result = _run(fx)
    assert result.status is Status.FAIL and "no option meets" in result.reason


def test_gain_options_and_an_unstable_one(fx):
    result = _run(fx, "options_k.json")
    assert result.status is Status.PASS and result.value == 2
    result = _run(fx, "options_k.json", options={"name": "K", "values": [-2.0]})
    assert result.status is Status.FAIL and "unstable" in result.reason


def test_locks_disagreement_and_unknowns(fx, monkeypatch):
    assert _run(fx, plant_sha256="sha256:" + "0" * 64).status is Status.FAIL
    req = fx / "requirements.toml"
    req.write_text(req.read_text("utf-8") + "\n[req.bandwidth]\nmax = 3.0\n")
    assert _run(fx).status is Status.INDETERMINATE
    req.write_text(FIXTURE.joinpath("requirements.toml").read_text("utf-8"))
    monkeypatch.setattr(closed_form, "overshoot_pct", lambda _z: 50.0)
    result = _run(fx)
    assert result.status is Status.INDETERMINATE and "disagree" in result.reason


def test_python_control_missing(fx, monkeypatch):
    def missing():
        raise ToolMissingError("tool_missing: python-control is not installed")

    monkeypatch.setattr(simulate, "_control", missing)
    assert _run(fx).status is Status.SKIPPED


def test_unknown_plant_kind():
    with pytest.raises(ValueError, match="unknown plant kind"):
        simulate.system({"kind": "third_order"}, 1.0)


def test_command_line(fx, capsys):
    assert cli.main(["control.options", "--input", str(fx / "options.json")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"
    assert cli.main(["control.nope", "--input", "-"]) == 2


def test_series_for_traces(fx):
    result = _run(fx, series_out="out/steps.csv")
    head = (fx / "out" / "steps.csv").read_text("utf-8").splitlines()[0]
    assert result.evidence["series"] == "out/steps.csv"
    assert head.split(",")[0] == "t" and "zeta=0.7" in head and len(head.split(",")) == 7
