"""eCVT pack on practice data: late re-engage fails, a unit with no source is INDETERMINATE."""

import builtins
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.verification.packs.ecvt import cli
from c5t.verification.packs.ecvt.checks import CHECKS
from c5t.verification.packs.ecvt.result import Status

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "fx_ecvt"


@pytest.fixture
def fx(tmp_path):
    dest = tmp_path / "fx_ecvt"
    shutil.copytree(FIXTURE, dest)
    return dest


def _run(fx, check, **change):
    data = json.loads((fx / "inputs" / f"{check}.json").read_text("utf-8"))
    data.update(change)
    return CHECKS[f"ecvt.{check}"](data, fx / "inputs")


def _set(fx, name, field, value):
    path = fx / "hardware.toml"
    text = path.read_text("utf-8")
    head, rest = text.split(f"[param.{name}]", 1)
    block, *tail = rest.split("\n\n", 1)
    lines = [ln for ln in block.splitlines() if not ln.startswith(f"{field} =")]
    lines.append(f"{field} = {json.dumps(value)}")
    path.write_text(
        head + f"[param.{name}]" + "\n".join(lines) + ("\n\n" + tail[0] if tail else "\n")
    )


def _trace(fx):
    subprocess.run(
        [
            sys.executable,
            "kernel/run_kernel.py",
            "--seed",
            "7",
            "--out",
            "out/trace.csv",
            "--params",
            "hardware.toml",
        ],
        cwd=fx,
        check=True,
    )


def test_late_reengage_fails_by_0592(fx):
    result = _run(fx, "reengage")
    assert result.status is Status.FAIL and result.value == pytest.approx(0.592)
    assert "+0.592 s" in result.reason


def test_fixed_delay_passes_and_short_traces_cannot_say(fx):
    _set(fx, "controller_extra_delay", "value", 0.1)
    _trace(fx)
    result = _run(fx, "reengage")
    assert result.status is Status.PASS and result.value == pytest.approx(-0.2)
    trace = fx / "out" / "trace.csv"
    rows = trace.read_text("utf-8").splitlines()
    trace.write_text("\n".join(rows[:1201]) + "\n")
    assert _run(fx, "reengage").status is Status.INDETERMINATE
    trace.write_text("\n".join(rows[:900]) + "\n")
    result = _run(fx, "reengage")
    assert result.status is Status.INDETERMINATE and "no re-engage" in result.reason


def test_changed_rule_is_caught(fx):
    rule = fx / "criteria" / "reengage.toml"
    rule.write_text(rule.read_text("utf-8").replace("deadline_s = 0.5", "deadline_s = 2.0"))
    result = _run(fx, "reengage")
    assert result.status is Status.FAIL and "the lock says" in result.reason


def test_units(fx, monkeypatch):
    result = _run(fx, "units")
    assert result.status is Status.INDETERMINATE and result.evidence["no_source"] == ["belt_mass"]
    _set(fx, "belt_mass", "source", "practice")
    assert _run(fx, "units").status is Status.PASS
    _set(fx, "clutch_engage_delay", "unit", "m")
    result = _run(fx, "units")
    assert result.status is Status.FAIL and "not [time]" in result.reason
    _set(fx, "clutch_engage_delay", "unit", "flurbs")
    assert "not a unit" in _run(fx, "units").reason
    assert _run(fx, "units", hardware_sha256="sha256:" + "0" * 64).status is Status.FAIL
    real_import = builtins.__import__

    def no_pint(name, *a, **k):
        if name == "pint":
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_pint)
    assert _run(fx, "units").status is Status.SKIPPED


def test_seeds(fx):
    assert _run(fx, "seeds").status is Status.PASS
    _set(fx, "controller_extra_delay", "value", 0.3)
    result = _run(fx, "seeds")
    assert result.status is Status.FAIL and "base (seed 7)" in result.reason


def test_seed_kernel_problems(fx):
    kernel = fx / "kernel" / "run_kernel.py"
    kernel.write_text(kernel.read_text("utf-8") + "\n# edited\n")
    result = _run(fx, "seeds")
    assert result.status is Status.INDETERMINATE and "locked kernel file changed" in result.reason
    data = json.loads((fx / "inputs" / "seeds.json").read_text("utf-8"))
    data["kernel"]["locked"] = {}
    data["kernel"]["argv"] = ["python", "-c", "raise SystemExit(3)"]
    assert "exit 3" in CHECKS["ecvt.seeds"](data, fx / "inputs").reason
    data["kernel"]["argv"] = ["/no/such/kernel"]
    assert CHECKS["ecvt.seeds"](data, fx / "inputs").status is Status.SKIPPED
    kernel.unlink()
    assert _run(fx, "seeds").status is Status.SKIPPED


def test_command_line(fx, capsys):
    assert cli.main(["ecvt.reengage", "--input", str(fx / "inputs" / "reengage.json")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"
    assert cli.main(["ecvt.nope", "--input", "-"]) == 2
    bad = fx / "bad.json"
    bad.write_text("[1]")
    assert cli.main(["ecvt.units", "--input", str(bad)]) == 2
