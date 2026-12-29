"""``c5t-check`` tests: golden JSON per registered check, and every no-verdict path.

The registry is built from the ``c5t.checks`` table in the consolidated project.
The tests prove the
declared targets import and run without a reinstall.
"""

from __future__ import annotations

import ast
import io
import json
import math
import tomllib
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest

import c5t.verification.packs.common
from c5t.verification.packs.common.cli import ENTRY_POINT_GROUP, main

PACKS = Path(__file__).resolve().parents[2]
GOLDEN = Path(__file__).resolve().parent / "golden"
SEED_ENV = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PYTHONHASHSEED": "0"}
EXIT = {"PASS": 0, "FAIL": 1, "INDETERMINATE": 3, "SKIPPED": 3}


def _declared_registry() -> dict[str, EntryPoint]:
    project = PACKS.parents[3] / "pyproject.toml"
    data = tomllib.loads(project.read_text(encoding="utf-8"))
    checks = data["project"]["entry-points"][ENTRY_POINT_GROUP]
    return {name: EntryPoint(name, target, ENTRY_POINT_GROUP) for name, target in checks.items()}


REGISTRY = _declared_registry()


def _run(argv: list[str], capsys: pytest.CaptureFixture[str], registry=REGISTRY):
    code = main(argv, registry=registry)
    out, err = capsys.readouterr()
    assert err == ""
    assert out.count("\n") == 1, "exactly one JSON line on stdout"
    return code, json.loads(out)


def _write(tmp_path: Path, text: str) -> str:
    path = tmp_path / "input.json"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_every_registered_check_has_a_golden_and_nothing_else_does():
    inputs = {p.name.removesuffix(".input.json") for p in GOLDEN.glob("*.input.json")}
    outputs = {p.name.removesuffix(".expected.json") for p in GOLDEN.glob("*.expected.json")}
    assert inputs == outputs == set(REGISTRY)
    for entry in REGISTRY.values():
        assert callable(entry.load())


@pytest.mark.parametrize("check_id", sorted(REGISTRY))
def test_golden(check_id: str, capsys: pytest.CaptureFixture[str], monkeypatch):
    for name, value in SEED_ENV.items():  # the optimization checks record these in evidence
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(PACKS)  # the data goldens name their files from here
    code, out = _run([check_id, "--input", str(GOLDEN / f"{check_id}.input.json")], capsys)
    # tool_version comes from the installed distribution; a bare EntryPoint has none.
    assert out.pop("tool_version") is None
    expected = json.loads((GOLDEN / f"{check_id}.expected.json").read_text(encoding="utf-8"))
    assert out == expected
    assert code == EXIT[out["status"]]


def _core_reason(payload: dict, criterion_unit: str) -> str:
    """The core verifier's value/unit acceptance rule; ``""`` when it accepts the payload.

    A copy of ``_parse_payload`` in src/c5t/verification/loop/verifier.py
    (c5t-f0-integration, last
    changed in 54deab5, lines 623-641), kept here instead of importing it because the
    core is not installed in the packs venv: a test that skips when a sibling checkout
    is absent would stop guarding exactly where nobody looks. Keep the two in step.
    """
    if "value" not in payload:
        return "value_missing"
    value = payload["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "value_invalid"
    if not math.isfinite(float(value)):
        return "value_not_finite"
    unit = payload.get("unit")
    if not isinstance(unit, str):
        return "unit_missing"
    if unit != criterion_unit:
        return "unit_mismatch"
    return ""


#: Goldens with no verdict: the core stops at exit 3 (rc_nonzero, verifier.py ``measure``)
#: and never reads value. control.stl needs rtamt for a verdict, absent outside the main checkout.
#: The firmware ones need a C compiler, Renode or a board; their goldens pin the answer without.
NO_VERDICT_GOLDENS = {
    "control.stl",
    "firmware.back_to_back",
    "firmware.board",
    "firmware.renode",
}


@pytest.mark.parametrize("check_id", sorted(REGISTRY))
def test_golden_verdict_has_a_value_and_unit_the_core_accepts(check_id: str):
    out = json.loads((GOLDEN / f"{check_id}.expected.json").read_text(encoding="utf-8"))
    if check_id in NO_VERDICT_GOLDENS:
        assert out["status"] == "INDETERMINATE"
        assert (out["value"], out["unit"]) == (None, None)
        return
    assert out["status"] in {"PASS", "FAIL"}
    value, unit = out["value"], out["unit"]
    assert isinstance(value, int | float) and not isinstance(value, bool)
    assert math.isfinite(value)
    assert isinstance(unit, str) and unit.strip()
    if unit == "bool":
        assert value == (out["status"] == "PASS")
    assert _core_reason(out, criterion_unit=unit) == ""


def test_core_rule_copy_rejects_what_the_core_rejects():
    assert _core_reason({"unit": "1"}, "1") == "value_missing"
    assert _core_reason({"value": True, "unit": "bool"}, "bool") == "value_invalid"
    assert _core_reason({"value": {"x": 1}, "unit": "1"}, "1") == "value_invalid"
    assert _core_reason({"value": 1}, "1") == "unit_missing"
    assert _core_reason({"value": 1, "unit": "dB"}, "deg") == "unit_mismatch"


_SMALL_LOOP = {"numerator": [0.5], "denominator": [1, 1], "stability_tol": 1e-9}
_NON_SMOOTH = {"steps": [0.1, 0.05, 0.025], "validity_domain": [0.01, 0.2], "regime": "non_smooth"}


@pytest.mark.parametrize(
    ("check_id", "payload", "status", "value", "unit", "core_reason"),
    [
        # Infinite margin: no finite number is honest, so the core must stop at INDETERMINATE.
        (
            "control.gain_margin",
            _SMALL_LOOP | {"required_db": 999, "imag_tol": 1e-12},
            "PASS",
            None,
            "dB",
            "value_invalid",
        ),
        (
            "control.phase_margin",
            _SMALL_LOOP | {"required_deg": 60},
            "PASS",
            None,
            "deg",
            "value_invalid",
        ),
        # non_smooth claims only "error falls at each refinement": a yes/no.
        ("numerics.convergence", _NON_SMOOTH | {"errors": [0.3, 0.2, 0.15]}, "PASS", 1, "bool", ""),
        ("numerics.convergence", _NON_SMOOTH | {"errors": [0.3, 0.2, 0.25]}, "FAIL", 0, "bool", ""),
    ],
)
def test_verdicts_without_a_finite_number(
    capsys, tmp_path, check_id, payload, status, value, unit, core_reason
):
    code, out = _run([check_id, "--input", _write(tmp_path, json.dumps(payload))], capsys)
    assert (code, out["status"], out["value"], out["unit"]) == (EXIT[status], status, value, unit)
    assert _core_reason(out, criterion_unit=unit) == core_reason
    if value is None:
        assert out["evidence"][f"infinite_{check_id.split('.')[1]}"] is True


def test_yes_no_fail_reports_zero_bool(capsys, tmp_path):
    code, out = _run(
        ["units.dimensions", "--input", _write(tmp_path, '{"actual": "N", "expected": "m"}')],
        capsys,
    )
    assert (code, out["status"], out["value"], out["unit"]) == (1, "FAIL", 0, "bool")


def test_same_unit_check_without_a_declared_unit_keeps_its_verdict(capsys, tmp_path):
    payload = json.loads((GOLDEN / "energy.balance.input.json").read_text(encoding="utf-8"))
    del payload["unit"]
    code, out = _run(["energy.balance", "--input", _write(tmp_path, json.dumps(payload))], capsys)
    assert (code, out["status"], out["value"], out["unit"]) == (0, "PASS", 0.0, None)


@pytest.mark.parametrize("unit", ["", "  ", 5])
def test_bad_declared_unit_is_indeterminate(capsys, tmp_path, unit):
    payload = json.loads((GOLDEN / "energy.balance.input.json").read_text(encoding="utf-8"))
    payload["unit"] = unit
    code, out = _run(["energy.balance", "--input", _write(tmp_path, json.dumps(payload))], capsys)
    _assert_no_verdict(code, out, "input_unit_invalid")


def _assert_no_verdict(code: int, out: dict, reason_code: str) -> None:
    assert code == 3
    assert out["status"] == "INDETERMINATE"
    assert reason_code in out["reason"]
    assert set(out) == {"value", "unit", "status", "evidence", "reason", "tool_version"}


def test_unknown_check_id_is_indeterminate(capsys, tmp_path):
    code, out = _run(["no.such.check", "--input", _write(tmp_path, "{}")], capsys)
    _assert_no_verdict(code, out, "unknown_check")
    assert out["evidence"]["error"] == "unknown_check"


def test_unknown_check_id_against_installed_entry_points(capsys, tmp_path):
    code, out = _run(["no.such.check", "--input", _write(tmp_path, "{}")], capsys, registry=None)
    _assert_no_verdict(code, out, "unknown_check")


@pytest.mark.parametrize(
    ("target", "error"),
    [
        ("math:sqrt", "TypeError"),  # raises: takes no keyword arguments
        ("c5t_no_such_pack:check", "ModuleNotFoundError"),  # target does not import
        ("builtins:dict", "TypeError"),  # returns a dict, not an OracleResult
    ],
)
def test_exception_inside_check_is_indeterminate(capsys, tmp_path, target, error):
    registry = {"boom": EntryPoint("boom", target, ENTRY_POINT_GROUP)}
    code, out = _run(["boom", "--input", _write(tmp_path, '{"x": -1}')], capsys, registry)
    _assert_no_verdict(code, out, "check 'boom' did not complete")
    assert out["evidence"]["error"] == error


@pytest.mark.parametrize(
    ("raw", "reason_code"),
    [
        (b"{not json", "input_invalid_json"),
        (b"[1, 2]", "input_not_object"),
        (b"\xff\xfe{", "input_unreadable"),  # not UTF-8
    ],
)
def test_bad_input_is_indeterminate(capsys, tmp_path, raw, reason_code):
    path = tmp_path / "input.json"
    path.write_bytes(raw)
    code, out = _run(["units.dimensions", "--input", str(path)], capsys)
    _assert_no_verdict(code, out, reason_code)


def test_missing_input_file_is_indeterminate(capsys, tmp_path):
    code, out = _run(["units.dimensions", "--input", str(tmp_path / "absent.json")], capsys)
    _assert_no_verdict(code, out, "input_unreadable")


def test_stdin_input(capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO('{"actual": "N", "expected": "m"}'))
    code, out = _run(["units.dimensions", "--input", "-"], capsys)
    assert (code, out["status"]) == (1, "FAIL")


def test_missing_input_argument_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["units.dimensions"], registry=REGISTRY)
    assert exc.value.code == 2
    assert capsys.readouterr().out == ""


def test_common_never_imports_other_packs():
    forbidden = {
        "c5t.verification.packs.phys",
        "c5t.verification.packs.control",
        "c5t.verification.packs.paper",
        "c5t.search.candidates",
    }
    src = Path(c5t.verification.packs.common.__file__).parent
    for path in src.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert not {n.split(".")[0] for n in names} & forbidden, f"{path.name} imports {names}"


def _kat_with_wrong_actual(golden: dict) -> dict:
    manifest = [dict(entry) for entry in golden["manifest"]]
    manifest[1]["actual"] = 0.6  # the oscillator gained energy
    return {"manifest": manifest}


#: check id -> (fields that make the golden a correct case, the mutant's one mistake, its reason)
PHYS_MUTANTS = {
    "energy.balance": ({}, {"final": 11.0}, "energy balance violated"),
    "energy.power_balance": ({"d_energy_dt": 5.0}, {"d_energy_dt": 4.0}, "power balance violated"),
    "equations.equivalent": ({}, {"expected": "y - x"}, "expressions differ at"),
    "equations.spec": ({}, {"expected_expr": "2*a*m"}, "expressions differ at"),
    # decay exp(-alpha k t) instead of exp(-alpha k^2 t)
    "exact.heat_mode": (
        {"x": 0.5, "observed": math.exp(-(math.pi**2) * 0.1)},
        {"observed": math.exp(-math.pi * 0.1)},
        "exceeds tolerance for fourier_mode",
    ),
    # source derived with the sign of the diffusion term flipped
    "exact.mms_heat_source": ({}, {"source": "-2*sin(x)*exp(-t)"}, "exceeds tolerance for"),
    # the simulation ignored the declared damping
    "exact.msd": ({}, {"damping": 1.0}, "exceeds tolerance for closed_form_msd"),
    # tau = R/C instead of R*C
    "exact.rc": (
        {"observed": 5 * (1 - math.exp(-1.0))},
        {"observed": 5 * (1 - math.exp(-1e-6))},
        "exceeds tolerance for closed_form_rc",
    ),
    # a hand-typed, wrongly rounded number
    "exact.arithmetic": ({}, {"observed": 7.72}, "exceeds tolerance for exact_arithmetic"),
    # the damping coefficient lost its label
    "provenance.origin": (
        {},
        {"numbers": [{"name": "b", "value": 0.5, "origin": "", "ref": "problem statement"}]},
        "b has no valid origin label",
    ),
    # the second derivation lost the sign of its exponent
    "equations.two_derivations": (
        {},
        {
            "derivations": [
                {"method": "separation of variables", "expression": "g*m/b*(1 - exp(-b*t/m))"},
                {"method": "integrating factor", "expression": "g*m/b*(1 - exp(b*t/m))"},
            ]
        },
        "integrating factor: expressions differ at",
    ),
    # the damping never cancels: no free fall when b -> 0
    "equations.limits": (
        {},
        {"expression": "m*g/b*(1 - exp(-t/m))"},
        "limit b -> 0 is oo",
    ),
    "kat.phys": ({}, _kat_with_wrong_actual, "actual differs from expected"),
    "numerics.bitwise": ({}, {"second": [1.0, math.nextafter(2.0, 3.0)]}, "differ bitwise"),
    # first-order errors declared as second order
    "numerics.convergence": ({}, {"errors": [0.01, 0.005, 0.0025]}, "order"),
    "numerics.lipschitz": ({}, {"ys": [0.0, 3.0, 4.0]}, "exceeds declared bound"),
    "numerics.well_posed": ({}, {"conditions": {"stable": False}}, "violated: stable"),
    "units.dimensions": ({}, {"expected": "J"}, "dimension"),
}


def test_every_phys_check_has_a_mutant():
    phys = {
        name
        for name, entry in REGISTRY.items()
        if entry.value.startswith("c5t.verification.packs.phys:")
    }
    assert set(PHYS_MUTANTS) == phys


@pytest.mark.parametrize("check_id", sorted(PHYS_MUTANTS))
def test_phys_correct_case_passes_and_its_mutant_fails(
    check_id: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    fields, mistake, reason = PHYS_MUTANTS[check_id]
    golden = json.loads((GOLDEN / f"{check_id}.input.json").read_text(encoding="utf-8"))
    correct = golden | fields
    code, out = _run([check_id, "--input", _write(tmp_path, json.dumps(correct))], capsys)
    assert (code, out["status"]) == (0, "PASS"), out["reason"]

    mutant = correct | (mistake(golden) if callable(mistake) else mistake)
    code, out = _run([check_id, "--input", _write(tmp_path, json.dumps(mutant))], capsys)
    assert (code, out["status"]) == (1, "FAIL"), out["reason"]
    assert reason in out["reason"]


def test_legacy_model_hashes_follow_displayed_names_and_reject_tampering():
    from c5t.verification.packs.entrypoints import _wire_evidence
    from c5t.verification.packs.model.hashing import params_hash

    meta = {"params": {"d": 2}, "params_hash": params_hash({"d": 2}), "model_hash": "source"}
    evidence = {"run": {"meta": meta}}
    result = _wire_evidence("model", evidence, {"d": "c"}, ({}, {}))
    shown = result["run"]["meta"]
    assert shown["params"] == {"c": 2}
    assert shown["params_hash"] == params_hash({"c": 2})
    assert shown["model_hash"] == meta["model_hash"]
    assert meta["params"] == {"d": 2}
    meta["params"]["d"] = 3
    with pytest.raises(ValueError, match="inconsistent params_hash"):
        _wire_evidence("model", evidence, {"d": "c"}, ({}, {}))


def test_legacy_optimization_checks_actual_input_hash_before_translation():
    from c5t.verification.packs.entrypoints import _wire_evidence
    from c5t.verification.packs.optimization.tools_info import input_hash

    current = {"params": {"d": 2}, "vary": ["d"]}
    requested = {"params": {"c": 2}, "vary": ["c"]}
    evidence = {"input_hash": input_hash(current)}
    inputs = (current, requested)
    result = _wire_evidence("optimization", evidence, {"d": "c"}, inputs)
    assert result["input_hash"] == input_hash(requested)
    assert evidence["input_hash"] == input_hash(current)
    current["vary"] = []
    with pytest.raises(ValueError, match="inconsistent input_hash"):
        _wire_evidence("optimization", evidence, {"d": "c"}, inputs)
