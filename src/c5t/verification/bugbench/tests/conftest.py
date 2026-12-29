"""Shared test helpers: a writable copy of FX-BUG and a bench with a state folder and the lock."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from c5t.verification.bugbench.bench import BENCH, Bench


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(BENCH, tmp_path / "FX-BUG")
    return tmp_path / "FX-BUG"


@pytest.fixture
def bench(root: Path, tmp_path: Path) -> Bench:
    base = Bench(root=root, state=tmp_path / "state")
    return Bench(root=root, state=base.state, criteria_lock=base.criteria().sha256)


def fix(root: Path, bug: str) -> str:
    return (root / "fixes" / f"{bug}.diff").read_text("utf-8")


def mutant(root: Path, name: str) -> str:
    return (root / "mutants" / name).read_text("utf-8")


def make_diff(root: Path, rel: str, *swaps: tuple[str, str]) -> str:
    """A unified diff of one project file with each (old, new) text swapped in."""
    import difflib

    old = (root / "project" / rel).read_text("utf-8")
    new = old
    for before, after in swaps:
        assert before in new, before
        new = new.replace(before, after)
    lines = difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{rel}", f"b/{rel}"
    )
    return "".join(lines)
