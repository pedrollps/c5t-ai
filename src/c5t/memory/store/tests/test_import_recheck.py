"""Tests for importing old history, STALE from Git, and the re-checker."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.memory.store.git_stale import mark_from_git
from c5t.memory.store.importer import import_history
from c5t.memory.store.items import ItemStatus
from c5t.memory.store.recheck import recheck_item, recheck_stale
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import item

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "PATH": "/usr/bin:/bin",
}


def test_import_is_unverified_scrubbed_and_idempotent(tmp_path: Path) -> None:
    rows = [
        {
            "error": "overshoot 9.1 > 8.0",
            "diff": "-kp=2\n+kp=3\n",
            "note": "v5.4 token ghp_" + "a" * 36,
            "commit": "abc",
            "files": ["src/ratio.c"],
        },
        {"error": "", "diff": "x"},
        "not an object",
    ]
    path = tmp_path / "old.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n\n")
    store = MemoryStore()
    first = import_history(store, path, scope="ratio_control")
    assert len(first.added) == 1 and len(first.skipped) == 3
    imported = store.get(first.added[0])
    assert imported is not None and imported.status is ItemStatus.UNVERIFIED
    assert imported.source == "import" and "ghp_" not in imported.text
    assert imported.diff and len(imported.diff) == 64
    second = import_history(store, path)
    assert second.added == [] and second.already == 1


def _git(root: Path, *args: str) -> str:
    argv = ["git", "-C", str(root), *args]
    done = subprocess.run(  # noqa: S603
        argv,
        check=True,
        env=GIT_ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return done.stdout.strip()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_stale_from_git_marks_only_items_whose_file_changed(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("y = 1\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "one")
    head = _git(tmp_path, "rev-parse", "HEAD")
    store = MemoryStore()
    store.add(item("P-A", "a holds", kind="param", commit=head, files=("a.py",)))
    store.add(item("P-B", "b holds", kind="param", commit=head, files=("b.py",)))
    store.add(item("P-C", "no commit", kind="param", files=("a.py",)))
    store.add(item("P-D", "bad commit", kind="param", commit="f" * 40, files=("a.py",)))
    (tmp_path / "a.py").write_text("x = 2\n")
    report = mark_from_git(store, tmp_path)
    assert report.stale == ["P-A"] and sorted(report.unchecked) == ["P-C", "P-D"]
    assert store.get("P-B").status is ItemStatus.VERIFIED


def _check(code: int) -> dict:
    return {"argv": [sys.executable, "-c", f"raise SystemExit({code})"], "expect_exit": 0}


def test_recheck_verdicts(tmp_path: Path) -> None:
    fact_ok = item("F-1", "fact", kind="param", extra={"check": _check(0)})
    fact_bad = item("F-2", "fact", kind="param", extra={"check": _check(1)})
    dead_still = item("D-1", "dead", kind="dead_end", source="judge", extra={"check": _check(1)})
    dead_fixed = item("D-2", "dead", kind="dead_end", source="judge", extra={"check": _check(0)})
    no_cmd = item("F-3", "fact", kind="param")
    broken = item("F-4", "fact", kind="param", extra={"check": {"argv": [str(tmp_path / "x")]}})
    got = {
        i.id: recheck_item(i, tmp_path).verdict
        for i in (fact_ok, fact_bad, dead_still, dead_fixed, no_cmd, broken)
    }
    assert got == {
        "F-1": "still_holds",
        "F-2": "not_confirmed",
        "D-1": "still_holds",
        "D-2": "fixed",
        "F-3": "not_confirmed",
        "F-4": "not_confirmed",
    }


def test_recheck_runs_only_stale_items(tmp_path: Path) -> None:
    store = MemoryStore()
    store.add(item("F-1", "fact", kind="param", files=("a.py",), extra={"check": _check(0)}))
    store.add(item("F-2", "fact", kind="param", extra={"check": _check(0)}))
    store.mark_stale(["a.py"])
    out = recheck_stale(store, tmp_path)
    assert [(r.item_id, r.verdict) for r in out] == [("F-1", "still_holds")]
    assert store.get("F-1").status is ItemStatus.STALE  # the re-checker only reports
