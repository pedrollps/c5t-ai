"""Red-first contract for D1: a base without c5t cannot use S's probe."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import attest, intent


@pytest.fixture(autouse=True)
def _attest_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_ATTEST_KEY", str(tmp_path / "attest.key"))


def _git(repo: Path, *args: str) -> str:
    result = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def test_base_probe_without_c5t_raises_base_probe_missing(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")

    with pytest.raises(intent.BaseProbeMissing), intent._base_probe_source(repo, base):
        pass


def _waiver_intent(intent_id: str = "CI-waiver", branch: str = "h1b-d1") -> intent.Intent:
    return intent.Intent(
        intent_id=intent_id,
        created_at="",
        kind="fix",
        title="",
        hypothesis="",
        evidence="",
        metric_name="",
        metric_unit="",
        baseline="",
        target="",
        comparator="",
        method="",
        scope=(),
        tests=(),
        risk="low",
        status="open",
        verified_at=None,
        detail="",
        base_sha="",
        scope_sha="",
        branch=branch,
    )


def _write_waiver(repo: Path, intent_id: str, paths: list[str]) -> None:
    hashes = {path: hashlib.sha256((repo / path).read_bytes()).hexdigest() for path in paths}
    target = repo / ".c5t" / "waivers" / "ADR-0037.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            {
                "adr": "ADR-0037",
                "branch": "h1b-d1",
                "kind": "fix",
                "intent_id": intent_id,
                "reason": "D1 test waiver",
                "approved_by": ["Owner", "Agent"],
                "allowed_paths": hashes,
            }
        ),
        encoding="utf-8",
    )


def test_waiver_rejects_a_changed_test_blob(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    first = tmp_path / "tests" / "test_a.py"
    first.write_text("VALUE = 0\n", encoding="utf-8")
    _write_waiver(tmp_path, "CI-waiver", ["tests/test_a.py"])
    first.write_text("VALUE = 1\n", encoding="utf-8")

    waiver, problem = intent._waiver_for(tmp_path, _waiver_intent())

    assert waiver is None
    assert problem == "waiver hash mismatch: tests/test_a.py"


def test_waiver_is_bound_to_its_intent(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("VALUE = 0\n", encoding="utf-8")
    _write_waiver(tmp_path, "CI-first", ["tests/test_a.py"])

    waiver, problem = intent._waiver_for(tmp_path, _waiver_intent("CI-second"))

    assert waiver is None
    assert problem == "waiver intent mismatch"


def _attestation_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test")
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    return repo, _git(repo, "rev-parse", "HEAD"), _git(repo, "write-tree")


def _write_attestation(
    repo: Path,
    *,
    intent_id: str = "CI-waiver",
    tree_sha: str,
    base_commit: str,
    approved_by: str = "Owner",
) -> Path:
    target = repo / ".c5t" / "attestations" / f"{intent_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "intent_id": intent_id,
        "tree_sha": tree_sha,
        "base_commit": base_commit[:7],
        "approved_by": approved_by,
        "exit_code": 0,
        "allowed_paths": [],
        "reason": "D1 test attestation",
    }
    record["mac"] = attest._sign(record, attest.load_key(create=True))
    target.write_text(json.dumps(record), encoding="utf-8")
    return target


def test_attestation_is_bound_to_the_staged_tree(tmp_path: Path) -> None:
    repo, base, tree = _attestation_repo(tmp_path)
    _write_attestation(repo, tree_sha=tree, base_commit=base)
    attestation, problem = intent._attestation_for(repo, _waiver_intent(), base)
    assert problem == ""
    assert attestation is not None


def test_attestation_rejects_tree_mismatch(tmp_path: Path) -> None:
    repo, base, _tree = _attestation_repo(tmp_path)
    _write_attestation(repo, tree_sha="0" * 40, base_commit=base)
    attestation, problem = intent._attestation_for(repo, _waiver_intent(), base)
    assert attestation is None
    assert "tree" in problem


def test_attestation_is_bound_to_its_intent(tmp_path: Path) -> None:
    repo, base, tree = _attestation_repo(tmp_path)
    _write_attestation(repo, intent_id="CI-other", tree_sha=tree, base_commit=base)
    attestation, _problem = intent._attestation_for(repo, _waiver_intent("CI-attest"), base)
    assert attestation is None


def test_attestation_requires_approved_by(tmp_path: Path) -> None:
    repo, base, tree = _attestation_repo(tmp_path)
    _write_attestation(repo, tree_sha=tree, base_commit=base, approved_by="")
    attestation, problem = intent._attestation_for(repo, _waiver_intent(), base)
    assert attestation is None
    assert "approv" in problem


def test_attestation_for_commit_falls_back_to_the_recorded_base(tmp_path: Path) -> None:
    repo, base, tree = _attestation_repo(tmp_path)
    _write_attestation(repo, tree_sha=tree, base_commit=base)
    _git(repo, "commit", "--allow-empty", "-qm", "head moved")
    head = _git(repo, "rev-parse", "HEAD")
    attestation, problem = intent._attestation_for_commit(repo, _waiver_intent(), head)
    assert problem == ""
    assert attestation is not None


def test_attestation_for_commit_without_a_file_is_none(tmp_path: Path) -> None:
    repo, base, _ = _attestation_repo(tmp_path)
    attestation, _problem = intent._attestation_for_commit(repo, _waiver_intent(), base)
    assert attestation is None


def test_attestation_for_commit_rejects_a_non_ancestor_base(tmp_path: Path) -> None:
    repo, base, tree = _attestation_repo(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.email", "test@example.invalid")
    _git(other, "config", "user.name", "Test")
    (other / "x").write_text("x\n", encoding="utf-8")
    _git(other, "add", ".")
    _git(other, "commit", "-qm", "other")
    foreign = _git(other, "rev-parse", "HEAD")
    _write_attestation(repo, tree_sha=tree, base_commit=foreign)
    attestation, _problem = intent._attestation_for_commit(repo, _waiver_intent(), base)
    assert attestation is None


def test_attestation_for_commit_rejects_a_malformed_recorded_base(tmp_path: Path) -> None:
    repo, base, tree = _attestation_repo(tmp_path)
    _write_attestation(repo, tree_sha=tree, base_commit="not-a-commit")
    attestation, _problem = intent._attestation_for_commit(repo, _waiver_intent(), base)
    assert attestation is None
