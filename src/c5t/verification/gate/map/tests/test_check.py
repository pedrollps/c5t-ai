"""Tests for MAP.md and its gate check, on a small fake repo."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.gate.map import check, map_file
from c5t.verification.gate.map.cli import main


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    files = {
        "src/c5t/core/lock.py": '"""A small file lock."""\n',
        "src/c5t/core/__init__.py": "",
        "src/c5t/judge/verdict.py": "# Writes the verdict | with a pipe.\n",
        "tests/test_lock.py": '"""Tests for the lock."""\n',
        ".venv/lib/x.py": "nothing\n",
        "node_modules/y.py": "nothing\n",
        "pkg.egg-info/z.py": "nothing\n",
    }
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def test_write_then_check_passes(repo: Path) -> None:
    check.write(repo)
    text = (repo / "MAP.md").read_text("utf-8")
    assert "## src/c5t/core" in text and "| `lock.py` | A small file lock. |" in text
    assert "with a pipe" in text and "\\|" in text
    assert ".venv" not in text and "node_modules" not in text and "egg-info" not in text
    result = check.run(repo)
    assert result.ok and result.files == 4


def test_stale_map_fails(repo: Path) -> None:
    check.write(repo)
    (repo / "src/c5t/core/new.py").write_text('"""Something new."""\n')
    result = check.run(repo)
    assert result.stale and not result.ok


def test_missing_line_fails_and_is_listed(repo: Path) -> None:
    (repo / "src/c5t/core/bad.py").write_text("import os\n")
    check.write(repo)
    result = check.run(repo)
    assert not result.stale and result.missing[0][0] == "src/c5t/core/bad.py"
    assert "**no job line**" in (repo / "MAP.md").read_text("utf-8")


def test_fixture_file_without_a_line_is_noted_not_failed(repo: Path) -> None:
    (repo / "fixtures/FX-BUG/tests").mkdir(parents=True)
    (repo / "fixtures/FX-BUG/tests/test_b1.py").write_text("import os\n")
    check.write(repo)
    result = check.run(repo)
    assert result.ok and result.files == 5
    assert map_file.FROZEN in (repo / "MAP.md").read_text("utf-8")


def test_render_is_stable(repo: Path) -> None:
    assert map_file.render(map_file.entries(repo)) == map_file.render(map_file.entries(repo))


def test_root_files_get_a_section(tmp_path: Path) -> None:
    (tmp_path / "setup.py").write_text('"""Builds the package."""\n')
    assert "## (root)" in map_file.render(map_file.entries(tmp_path))


def test_cli(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(repo)]) == 1
    assert json.loads(capsys.readouterr().out)["stale_map"] is True
    assert main(["write", str(repo)]) == 0
    capsys.readouterr()
    assert main(["check", str(repo)]) == 0
    capsys.readouterr()
    assert main(["missing", str(repo)]) == 0
    capsys.readouterr()
    (repo / "x.py").write_text("pass\n")
    assert main(["missing", str(repo)]) == 1
    assert json.loads(capsys.readouterr().out)["missing"][0]["file"] == "x.py"
    assert main(["check", str(repo / "nope")]) == 2
