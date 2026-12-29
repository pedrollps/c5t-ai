"""gate.repo: every fast gate step on a folder, one verdict, and why when it isn't PASS."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys

import pytest

from c5t.verification.checkrun import gate

pytest.importorskip("c5t.verification.gate.map", reason="the file map step runs the map tool")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("C5T_GATE_CACHE", str(tmp_path / "gate-cache.json"))  # a cache of its own
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "__init__.py").write_text("")
    (tmp_path / "src" / "pkg" / "add.py").write_text(
        '"""Adds two numbers."""\n\n\ndef add(a: int, b: int) -> int:\n    return a + b\n'
    )
    (tmp_path / "src" / "pkg" / "__main__.py").write_text(
        '"""Prints a sum."""\n\nfrom pkg.add import add\n\nprint(add(1, 2))\n'
    )
    subprocess.run(
        [sys.executable, "-m", gate.MAP_MODULE, "write", str(tmp_path)],
        check=True,
        capture_output=True,
    )
    return tmp_path


def test_a_clean_repo_passes(repo) -> None:
    for tool in ("ruff", "lizard", "vulture"):
        pytest.importorskip(tool)
    result = gate.gate_repo({"root": str(repo)}, repo)
    assert result.status.value == "PASS", result.evidence
    steps = [s["step"] for s in result.evidence["steps"]]
    assert steps == ["lint", "size", "dead code", "file map"]


def test_a_failing_step_fails_the_gate(repo) -> None:
    pytest.importorskip("ruff")
    (repo / "src" / "pkg" / "add.py").write_text('"""Adds."""\nimport os\n')
    result = gate.gate_repo({"root": "."}, repo)
    assert result.status.value == "FAIL" and "lint" in result.reason and "file map" in result.reason


def test_missing_tools_and_contracts(repo, monkeypatch) -> None:
    (repo / "pyproject.toml").write_text("[tool.importlinter]\nroot_package = 'pkg'\n")
    names = [name for name, _ in gate.steps(repo)]
    assert names[-1] == "machine rule"
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(gate.shutil, "which", lambda *a, **k: None)
    result = gate.gate_repo({"root": str(repo)}, repo)
    assert result.status.value == "INDETERMINATE" and "tool missing" in result.reason
    assert gate.gate_repo({"root": "nope"}, repo).reason.startswith("bad input")


def test_command_line(repo, tmp_path, capsys) -> None:
    path = tmp_path / "g.json"
    path.write_text(json.dumps({"root": str(repo)}))
    assert gate.main(["gate.repo", "--input", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] in ("PASS", "INDETERMINATE")


def test_a_repeat_on_the_same_files_reuses_the_passes(repo, tmp_path, monkeypatch) -> None:
    for tool in ("ruff", "lizard", "vulture"):
        pytest.importorskip(tool)
    monkeypatch.setenv("C5T_GATE_CACHE", str(tmp_path / "cache.json"))
    first = gate.gate_repo({"root": str(repo)}, repo)
    assert first.status.value == "PASS" and not any("cached" in s for s in first.evidence["steps"])
    again = gate.gate_repo({"root": str(repo)}, repo)
    assert again.status.value == "PASS"
    assert all("cached" in s for s in again.evidence["steps"]), again.evidence
    (repo / "src" / "pkg" / "add.py").write_text(
        '"""Adds two numbers."""\n\n\ndef add(a: int, b: int) -> int:\n    return b + a\n'
    )
    changed = {s["step"]: s for s in gate.gate_repo({"root": str(repo)}, repo).evidence["steps"]}
    assert not any("cached" in s for s in changed.values())  # one byte changed: every step reruns
    assert changed["size"]["measured"] == 1  # but lizard only measures the changed file


def test_a_failure_is_never_kept(repo, tmp_path, monkeypatch) -> None:
    pytest.importorskip("ruff")
    monkeypatch.setenv("C5T_GATE_CACHE", str(tmp_path / "cache.json"))
    (repo / "src" / "pkg" / "add.py").write_text('"""Adds."""\nimport os\n')
    for _ in range(2):
        result = gate.gate_repo({"root": str(repo)}, repo)
        assert result.status.value == "FAIL" and "lint" in result.reason
        lint = next(s for s in result.evidence["steps"] if s["step"] == "lint")
        assert "cached" not in lint


def test_cache_off(repo, tmp_path, monkeypatch) -> None:
    pytest.importorskip("ruff")
    monkeypatch.setenv("C5T_GATE_CACHE", "0")
    for _ in range(2):
        steps = gate.gate_repo({"root": str(repo)}, repo).evidence["steps"]
        assert not any("cached" in s for s in steps)


def test_split_staging_checks_entire_tree_and_invalidates_cache(repo, tmp_path):
    for tool in ("ruff", "lizard", "vulture"):
        pytest.importorskip(tool)
    staging = tmp_path / "split"
    (staging / "checkrun" / "src").mkdir(parents=True)
    source = staging / "model" / "src" / "probe.py"
    source.parent.mkdir(parents=True)
    source.write_text('"""An initially clean module."""\n')
    subprocess.run(
        [sys.executable, "-m", gate.MAP_MODULE, "write", str(staging)],
        check=True,
        capture_output=True,
    )
    assert gate.steps(repo)[0][1][-1] == "src"
    assert gate.gate_repo({"root": str(staging)}, staging).status.value == "PASS"
    source.write_text('"""An initially clean module."""\nimport os\n')
    result = gate.gate_repo({"root": str(staging)}, staging)
    assert result.status.value == "FAIL" and "lint" in result.reason
