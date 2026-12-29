"""Tests for worker Lean proofs: Lean (here a fake) accepts or refuses, the lock always holds."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.packs.lean import backends, proposal, registry
from c5t.verification.packs.lean.propose_cli import main
from c5t.verification.packs.lean.result import (
    BadInputError,
    LeanTimeoutError,
    Status,
    ToolMissingError,
)
from c5t.verification.packs.lean.tests.conftest import FakeBackend

CLAIM_ID = "LEAN-2ND-STABLE"


@pytest.fixture
def claim() -> registry.Claim:
    return registry.load(registry.DEFAULT_REGISTRY)[CLAIM_ID]


def _original(claim: registry.Claim, project: Path) -> str:
    return (project / claim.file).read_text("utf-8")


def _use(monkeypatch: pytest.MonkeyPatch, fb: FakeBackend) -> FakeBackend:
    monkeypatch.setattr(backends, "select", lambda name: fb)
    return fb


def test_task_keeps_the_lock_and_hides_the_proof(claim, project) -> None:
    text = proposal.task_text(claim, project)
    assert "sorry" in text and "nlinarith" not in text and claim.claim in text
    skel = proposal.skeleton(claim, project)
    assert registry.statement_hash(claim, skel) == claim.lock


def test_a_good_proof_passes_with_author_not_reviewer(claim, project, monkeypatch) -> None:
    fb = _use(monkeypatch, FakeBackend())
    result = proposal.check(claim, _original(claim, project), "pi", project, "lake")
    assert result.status is Status.PASS, result.reason
    assert result.receipt["proposal"] == {
        "author": "pi",
        "reviewer": "lean-kernel",
        "sha256": result.proposal_sha256,
    }
    assert result.receipt["verdict"] == "PASS" and "#print axioms" in fb.calls[0]
    assert not list(project.glob("**/*proposal*"))  # nothing written into the proofs folder


def test_sorry_is_refused_before_lean(claim, project, monkeypatch) -> None:
    fb = _use(monkeypatch, FakeBackend())
    result = proposal.check(claim, proposal.skeleton(claim, project), "pi", project)
    assert result.status is Status.FAIL and "forbidden" in result.reason and fb.calls == []


def test_changing_the_statement_is_refused(claim, project, monkeypatch) -> None:
    _use(monkeypatch, FakeBackend())
    weaker = _original(claim, project).replace("(hζ : 0 < ζ)", "(hζ : 0 ≤ ζ)")
    result = proposal.check(claim, weaker, "pi", project)
    assert result.status is Status.FAIL and "locked statement" in result.reason


@pytest.mark.parametrize(
    ("fb", "status", "words"),
    [
        (FakeBackend(extra="error:unknown tactic"), Status.FAIL, "does not compile"),
        (FakeBackend(line="'{name}' depends on axioms: [sorryAx]"), Status.FAIL, "axioms"),
        (FakeBackend(exc=LeanTimeoutError("timed out")), Status.INDETERMINATE, "timed out"),
        (FakeBackend(exc=ToolMissingError("lake not found")), Status.SKIPPED, "tool_missing"),
    ],
)
def test_lean_outcomes(claim, project, monkeypatch, fb, status, words) -> None:
    _use(monkeypatch, fb)
    result = proposal.check(claim, _original(claim, project), "codex", project)
    assert result.status is status and words in result.reason


def test_lean_kernel_cant_be_the_author(claim, project) -> None:
    with pytest.raises(BadInputError, match="author"):
        proposal.check(claim, "x", "lean-kernel", project)


def test_missing_theorem_and_no_lock(claim, project, monkeypatch) -> None:
    _use(monkeypatch, FakeBackend())
    gone = proposal.check(claim, "import Mathlib\n", "pi", project)
    assert gone.status is Status.FAIL and "not found" in gone.reason
    unlocked = registry.Claim(**{**claim.__dict__, "lock": ""})
    result = proposal.check(unlocked, _original(claim, project), "pi", project)
    assert result.status is Status.INDETERMINATE
    with pytest.raises(BadInputError, match="not found"):
        proposal.skeleton(registry.Claim(**{**claim.__dict__, "theorem": "C5t.X.nope"}), project)


def test_cli(claim, project, tmp_path, monkeypatch, capsys) -> None:
    _use(monkeypatch, FakeBackend())
    base = ["--claim", CLAIM_ID, "--project", str(project)]
    assert main(["task", *base]) == 0
    assert "sorry" in capsys.readouterr().out
    good = tmp_path / "p.lean"
    good.write_text(_original(claim, project))
    assert main(["check", *base, "--file", str(good), "--author", "pi"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"
    good.write_text(proposal.skeleton(claim, project))
    assert main(["check", *base, "--file", str(good), "--author", "pi"]) == 1
    capsys.readouterr()
    assert main(["task", "--claim", "NOPE"]) == 2
