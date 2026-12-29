"""Direct coverage for the staged-path rule behind the D1 attestation commit."""

from __future__ import annotations

from pathlib import Path

from c5t.core.process import run_tool
from c5t.verification.loop import intent


def _intent(scope: tuple[str, ...]) -> intent.Intent:
    return intent.Intent(
        "CI-test",
        "",
        "chore",
        "attest",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        scope,
        (),
        "low",
        "open",
        None,
        "",
    )


def _repo(tmp_path: Path, *, stage: bool = True) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_tool(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.py").write_text("A = 1\n", encoding="utf-8")
    if stage:
        run_tool(["git", "add", "a.py"], cwd=repo, check=True)
    return repo


def test_attestation_allows_a_path_it_covers(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert (
        intent._attestation_paths_problem(repo, _intent(("a.py",)), {"allowed_paths": ["a.py"]})
        is None
    )


def test_intent_scope_covers_a_path_missing_from_the_attestation(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert (
        intent._attestation_paths_problem(repo, _intent(("a.py",)), {"allowed_paths": ["other.py"]})
        is None
    )


def test_neither_the_attestation_nor_the_scope_covers_the_path(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    problem = intent._attestation_paths_problem(
        repo, _intent(("b.py",)), {"allowed_paths": ["other.py"]}
    )
    assert problem == "attestation does not cover staged path a.py"


def test_an_attestation_without_allowed_paths_falls_back_to_scope(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert intent._attestation_paths_problem(repo, _intent(("a.py",)), {}) is None


def test_nothing_staged_has_no_problem(tmp_path: Path) -> None:
    repo = _repo(tmp_path, stage=False)
    assert (
        intent._attestation_paths_problem(repo, _intent(("a.py",)), {"allowed_paths": ["other.py"]})
        is None
    )
