"""Z3 finds the clashing requirements and the best bound; CLIPS rules flag the late re-engage."""

import json
from pathlib import Path

import pytest

from c5t.verification.packs.reason.cli import main
from c5t.verification.packs.reason.expr import FormulaError, to_z3
from c5t.verification.packs.reason.requirements import check_requirements
from c5t.verification.packs.reason.result import Status
from c5t.verification.packs.reason.rules import check_rules, samples

z3 = pytest.importorskip("z3")
pytest.importorskip("clips")

HERE = Path(__file__).parents[1] / "fixtures" / "ecvt_reengage" / "inputs"


def _run(name: str, check) -> dict:
    data = json.loads((HERE / f"{name}.json").read_text("utf-8"))
    return check(data, HERE)


def test_practice_requirements_clash_and_z3_names_them() -> None:
    result = _run("conflict", check_requirements)
    assert result.status is Status.FAIL
    ids = {c["id"] for c in result.evidence["conflict"]}
    assert {"R-RE1", "R-BELT", "R-CLAMP", "R-CTRL"} <= ids
    # without the 0.5 s deadline, the soonest re-engage is 0.01 + 0.2 + 1800/4000 = 0.66 s
    assert result.evidence["bound"]["value"] == pytest.approx(0.66, abs=1e-3)


def test_raised_belt_limit_lets_them_hold() -> None:
    result = _run("fixed", check_requirements)
    assert result.status is Status.PASS
    assert result.value == pytest.approx(0.435, abs=1e-3)  # 0.01 + 0.2 + 1800/8000


def test_the_practice_design_breaks_the_deadline() -> None:
    result = _run("design", check_requirements)
    assert result.status is Status.FAIL
    ids = {c["id"] for c in result.evidence["conflict"]}
    assert "design:t_ctrl" in ids and "R-RE1" in ids and "R-BELT" not in ids


def test_a_changed_requirements_file_is_refused(tmp_path) -> None:
    data = json.loads((HERE / "fixed.json").read_text("utf-8"))
    data["requirements_sha256"] = "sha256:" + "0" * 64
    assert check_requirements(data, HERE).status is Status.FAIL


def test_rules_flag_the_late_reengage_like_the_ecvt_check() -> None:
    result = _run("rules", check_rules)
    assert result.status is Status.FAIL
    late = next(f for f in result.evidence["findings"] if f["rule"] == "late-reengage")
    assert "0.592 s late" in late["text"]  # the same lateness as ecvt.reengage on its fixture
    assert {f["rule"] for f in result.evidence["findings"]} == {
        "late-reengage",
        "engaged-in-neutral",
        "hot-belt",
    }


def test_sample_marks() -> None:
    rows = [
        {"t": "0", "drive_cmd": "NEUTRAL", "drive_state": "OPEN"},
        {"t": "1", "drive_cmd": "DRIVE", "drive_state": "OPEN"},
        {"t": "2", "drive_cmd": "DRIVE", "drive_state": "ENGAGED"},
    ]
    facts = samples(rows)
    assert "(first-of-request yes)" in facts[1] and "(first-engaged yes)" in facts[2]
    assert "(first-of-request no)" in facts[2]


def test_formulas_allow_only_arithmetic_and_logic() -> None:
    names = {"x": z3.Real("x"), "y": z3.Real("y")}
    assert str(to_z3("0 < x <= 2 * y and not y == 3", names, z3))
    assert to_z3("implies(x > 1, y > 1)", names, z3) is not None
    for bad in ("__import__('os')", "x.real", "z > 1", "x ** 2", "[x]"):
        with pytest.raises(FormulaError):
            to_z3(bad, names, z3)


def test_cli(capsys) -> None:
    assert main(["reason.requirements", "--input", str(HERE / "fixed.json")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"
