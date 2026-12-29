"""Tests both checks' verdicts with a fake Lean, and the statement mutants from the fixtures."""

import json
from pathlib import Path

import pytest

from c5t.verification.packs.lean import checks, registry
from c5t.verification.packs.lean.result import (
    LeanTimeoutError,
    LeanToolError,
    Status,
    ToolMissingError,
)
from c5t.verification.packs.lean.tests.conftest import FakeBackend, edit

ALL = list(registry.load(registry.DEFAULT_REGISTRY))
SCHEMA = json.loads((Path(__file__).parent / "fixtures/receipt.v2.standin.json").read_text("utf-8"))


def run(check, project, registry_copy, **data):
    data = {"project": str(project), "registry": str(registry_copy), **data}
    return checks.CHECKS[check](data, Path("/"))


def test_statements_pass_on_bundled_proofs(project, registry_copy):
    res = run("lean.statements", project, registry_copy)
    assert res.status is Status.PASS, res.reason
    assert res.value == len(ALL) and res.evidence["lean_run"] is False


def test_default_paths_use_the_bundled_project():
    res = checks.check_statements({}, Path("/"))
    assert res.status is Status.PASS


# Statement mutants: each is a plan fixture mutant moved into the locked statement.
MUTANTS = [
    (
        "RcFilter.lean",
        "|output (Real.exp (-dt / tau)) y0 u n|",
        "|output (Real.exp (-tau / dt)) y0 u n|",
    ),
    (
        "RcFilter.lean",
        "|output (Real.exp (-dt / tau)) y0 u n|",
        "|output (Real.exp (dt / tau)) y0 u n|",
    ),
    (
        "RcFilter.lean",
        "def step (a y x : ℝ) : ℝ := a * y + (1 - a) * x",
        "def step (a y x : ℝ) : ℝ := a * y + (1 + a) * x",
    ),
    ("SecondOrder.lean", "(hζ : 0 < ζ)", "(hζ : 0 ≤ ζ)"),
    (
        "MsdEnergy.lean",
        "HasDerivAt (energy m k x v) (-(c * (v t * v t))) t",
        "HasDerivAt (energy m k x v) (c * (v t * v t)) t",
    ),
    (
        "MsdEnergy.lean",
        "m * (v t * v t) / 2 + k * (x t * x t) / 2",
        "m * (v t * v t) + k * (x t * x t) / 2",
    ),
    (
        "DcMotor.lean",
        "kt * (b * V / (R * b + kt * ke)) = b *",
        "ke * (b * V / (R * b + kt * ke)) = b *",
    ),
    ("Pendulum.lean", "|Real.sin θ - θ| ≤ |θ| / 400", "Real.sin θ = θ"),
]


@pytest.mark.parametrize(
    ("name", "old", "new"), MUTANTS, ids=[f"{m[0]}:{i}" for i, m in enumerate(MUTANTS)]
)
def test_statement_mutants_fail(project, registry_copy, name, old, new):
    edit(project / "C5tProofs" / name, old, new)
    res = run("lean.statements", project, registry_copy)
    assert res.status is Status.FAIL
    assert "differs from the locked one" in res.reason


def test_sorry_in_a_proof_fails_before_lean(project, registry_copy, fake):
    fb = fake()
    edit(project / "C5tProofs/Pendulum.lean", "  nlinarith\n\nend", "  sorry\n\nend")
    res = run("lean.theorem", project, registry_copy, claims=["LEAN-DERIV-SMALL-ANGLE"])
    assert res.status is Status.FAIL and "forbidden word 'sorry'" in res.reason
    assert fb.calls == []


def test_missing_proof_file_and_escape(project, registry_copy):
    (project / "C5tProofs/DcMotor.lean").unlink()
    res = run("lean.statements", project, registry_copy, claims=["LEAN-DCM-LINE"])
    assert res.status is Status.FAIL and "bad proof file" in res.reason
    edit(registry_copy, 'file = "C5tProofs/Pendulum.lean"', 'file = "../../etc/passwd"')
    res = run("lean.statements", project, registry_copy, claims=["LEAN-DERIV-SMALL-ANGLE"])
    assert res.status is Status.FAIL and "outside the project" in res.reason


def test_no_lock_is_indeterminate(project, registry_copy):
    text = registry_copy.read_text("utf-8")
    lock = registry.load(registry_copy)["LEAN-2ND-STABLE"].lock
    registry_copy.write_text(text.replace(f'"{lock}"', '""'), encoding="utf-8")
    res = run("lean.statements", project, registry_copy, claims=["LEAN-2ND-STABLE"])
    assert res.status is Status.INDETERMINATE and "no locked statement" in res.reason


def test_theorem_pass_with_fake_lean(project, registry_copy, fake):
    fb = fake()
    res = run("lean.theorem", project, registry_copy)
    assert res.status is Status.PASS, res.reason
    assert len(fb.calls) == 5  # one run per proof file
    assert res.evidence["toolchain"]["lean_pin"] == "leanprover/lean4:v4.37.0"
    assert res.evidence["claims"]["LEAN-MSD-ENERGY"]["axioms"] == [
        "Classical.choice",
        "Quot.sound",
        "propext",
    ]


def test_receipts_fit_the_v2_schema(project, registry_copy, fake):
    jsonschema = pytest.importorskip("jsonschema")
    fake()
    res = run("lean.theorem", project, registry_copy)
    receipts = res.to_dict()["evidence"]["receipts"]
    assert [r["claim_id"] for r in receipts] == ALL
    for r in receipts:
        jsonschema.validate(r, SCHEMA)
        assert r["layer"] == "3" and r["verdict"] == "PASS"


@pytest.mark.parametrize(
    ("kwargs", "status", "words"),
    [
        ({"extra": "error:unknown identifier 'foo'"}, Status.FAIL, "does not compile"),
        ({"extra": "warning:declaration uses 'sorry'"}, Status.FAIL, "uses sorry"),
        ({"line": "'{name}' depends on axioms: [propext, sorryAx]"}, Status.FAIL, "sorryAx"),
        ({"line": "nothing useful"}, Status.INDETERMINATE, "no axiom report"),
        ({"exc": LeanTimeoutError("lean took longer")}, Status.INDETERMINATE, "longer"),
        ({"exc": LeanToolError("LeanInteract failed")}, Status.INDETERMINATE, "failed"),
    ],
)
def test_theorem_verdicts(project, registry_copy, fake, kwargs, status, words):
    fake(**kwargs)
    res = run("lean.theorem", project, registry_copy, claims=["LEAN-2ND-STABLE"])
    assert res.status is status and words in res.reason
    assert res.to_dict()["evidence"]["receipts"][0]["verdict"] == status.value


@pytest.mark.parametrize(
    ("optional", "status"), [(True, Status.SKIPPED), (False, Status.INDETERMINATE)]
)
def test_tool_missing(project, registry_copy, monkeypatch, optional, status):
    def missing(name):
        raise ToolMissingError("lake not found")

    monkeypatch.setattr(checks.backends, "select", missing)
    res = run("lean.theorem", project, registry_copy, optional=optional)
    assert res.status is status and res.reason.startswith("tool_missing:")


def test_tool_missing_during_run(project, registry_copy, fake):
    fake(exc=ToolMissingError("toolchain does not start"))
    res = run("lean.theorem", project, registry_copy, optional=True, claims=["LEAN-DCM-LINE"])
    assert res.status is Status.SKIPPED


def test_mixed_claims_report_the_worst(project, registry_copy, fake):
    fake()
    edit(project / "C5tProofs/SecondOrder.lean", "(hζ : 0 < ζ)", "(hζ : 0 ≤ ζ)")
    res = run("lean.theorem", project, registry_copy)
    assert res.status is Status.FAIL and res.value == len(ALL) - 1
    assert res.reason.endswith("(claim LEAN-2ND-STABLE)")


@pytest.mark.parametrize(
    "data",
    [
        {"claims": ["NOPE"]},
        {"claims": []},
        {"backend": "coq"},
        {"timeout_s": 0},
        {"timeout_s": True},
        {"optional": "yes"},
        {"project": ""},
        {"project": "does/not/exist"},
    ],
)
def test_bad_input(data, tmp_path):
    for check in checks.CHECKS.values():
        res = check(data, tmp_path)
        assert res.status is Status.FAIL and res.reason.startswith("bad input")


def test_fake_backend_reports_extra_message():
    fb = FakeBackend(extra="info:hello")
    out = fb.run(Path("."), "#print axioms A.t\n", 1)
    assert out.messages[0].text == "hello"
