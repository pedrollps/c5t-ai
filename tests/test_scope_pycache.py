"""Bytecode caches are not "dirty outside scope" (the owner, 13/12); anything else still is."""

from __future__ import annotations

from pathlib import Path

from c5t.core.process import run_tool
from c5t.verification.loop import intent


def _git(repo: Path, *args: str) -> None:
    run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _repo(root: Path) -> Path:
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    return root  # no .gitignore: git reports __pycache__ as untracked


def test_untracked_pycache_is_ignored(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    for folder in (repo / "__pycache__", repo / "tests" / "__pycache__"):
        folder.mkdir(parents=True)
        (folder / "calc.cpython-312.pyc").write_bytes(b"\0")
    assert intent._dirty_outside_scope(repo, ("calc.py",)) == []


def test_pyc_outside_pycache_still_counts(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    (repo / "calc.pyc").write_bytes(b"\0")
    (repo / "notes.txt").write_text("x\n", encoding="utf-8")
    assert intent._dirty_outside_scope(repo, ("calc.py",)) == ["calc.pyc", "notes.txt"]


def test_tracked_pycache_change_still_counts(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    cached = repo / "__pycache__" / "calc.cpython-312.pyc"
    cached.parent.mkdir()
    cached.write_bytes(b"\0")
    _git(repo, "add", "-f", "__pycache__")
    _git(repo, "commit", "-qm", "cache committed")
    cached.write_bytes(b"\1")
    assert intent._dirty_outside_scope(repo, ("calc.py",)) == ["__pycache__/calc.cpython-312.pyc"]
