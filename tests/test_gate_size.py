"""Test gate size, including real pylint blocks 801 lines and ignores repo pylintrc."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.loop import gate, paths


def _profile(tmp_path: Path, baseline: str = "") -> gate.Profile:
    (tmp_path / "baseline.txt").write_text(baseline, encoding="utf-8")
    config = tmp_path / "HARNESS_GATES.yaml"
    config.write_text(
        """version: 1
profiles:
  test:
    root: pkg
    thresholds:
      file_lines: {warn: 500, block: 800}
    size_paths: [pkg]
    size_baseline: baseline.txt
    tools:
      required: [ruff]
""",
        encoding="utf-8",
    )
    return gate.load_profile("test", config)


def _fake_pylint(monkeypatch: pytest.MonkeyPatch, counts: dict[str, int]) -> None:
    messages = [
        {
            "path": name.replace("/", "\\"),
            "symbol": "too-many-lines",
            "message": f"Too many lines in module ({lines}/500)",
        }
        for name, lines in counts.items()
    ]
    monkeypatch.setattr(gate, "resolve_tool", lambda name: name)
    monkeypatch.setattr(gate, "run_command", lambda *a, **k: (16, json.dumps(messages)))


def _write_lines(path: Path, lines: int, header: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "x = 1\n" * (lines - bool(header)), encoding="utf-8")


def test_real_pylint_blocks_801_lines_and_ignores_repo_pylintrc(tmp_path: Path) -> None:
    _write_lines(tmp_path / "pkg" / "big.py", 801)
    _write_lines(tmp_path / "pkg" / "edge.py", 800)
    # A planted config must not hide the file or raise the limit.
    (tmp_path / ".pylintrc").write_text(
        "[MAIN]\nignore=big.py\nmax-module-lines=5000\n", encoding="utf-8"
    )
    check = gate.file_size_check(_profile(tmp_path), tmp_path)
    assert check.status == "fail"
    assert check.value == "1 blocked / 1 warn"
    assert check.details == "pkg/big.py=801; pkg/edge.py=800"


def test_real_pylint_suppression_pragmas_block(tmp_path: Path) -> None:
    _write_lines(tmp_path / "pkg" / "skipped.py", 900, "# pylint: skip-file\n")
    _write_lines(tmp_path / "pkg" / "silenced.py", 900, "# pylint: disable=too-many-lines\n")
    check = gate.file_size_check(_profile(tmp_path), tmp_path)
    assert check.status == "fail"
    assert check.value == "2 blocked / 0 warn"
    assert "pkg/skipped.py" in check.details
    assert "pkg/silenced.py" in check.details


def test_800_lines_warns_not_blocks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_pylint(monkeypatch, {"pkg/a.py": 800})
    check = gate.file_size_check(_profile(tmp_path), tmp_path)
    assert check.status == "warn"
    assert check.details == "pkg/a.py=800"


def test_501_lines_warns(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_pylint(monkeypatch, {"pkg/a.py": 501})
    assert gate.file_size_check(_profile(tmp_path), tmp_path).status == "warn"


def test_baseline_file_at_its_length_warns(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_pylint(monkeypatch, {"pkg/old.py": 900})
    check = gate.file_size_check(_profile(tmp_path, "# legacy\npkg/old.py 900\n"), tmp_path)
    assert check.status == "warn"
    assert check.details == "pkg/old.py=900 (baseline 900)"


def test_baseline_file_grown_by_one_blocks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_pylint(monkeypatch, {"pkg/old.py": 901})
    check = gate.file_size_check(_profile(tmp_path, "pkg/old.py 900\n"), tmp_path)
    assert check.status == "fail"
    assert check.details == "pkg/old.py=901 (grew past baseline 900)"


def test_baseline_entry_for_deleted_file_is_harmless(tmp_path: Path) -> None:
    _write_lines(tmp_path / "pkg" / "small.py", 10)
    check = gate.file_size_check(_profile(tmp_path, "pkg/gone.py 900\n"), tmp_path)
    assert check.status == "pass"


def test_missing_pylint_is_error_and_blocks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(gate, "resolve_tool", lambda name: None)
    check = gate.file_size_check(_profile(tmp_path), tmp_path)
    assert check.status == "error"
    assert "file_lines" not in gate.load_profile("c5t-core").advisory


def test_unreadable_pylint_output_is_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(gate, "resolve_tool", lambda name: name)
    monkeypatch.setattr(gate, "run_command", lambda *a, **k: (0, "pylint crashed"))
    assert gate.file_size_check(_profile(tmp_path), tmp_path).status == "error"


def test_core_profile_limits_and_repo_baseline_hold() -> None:
    profile = gate.load_profile("c5t-core")
    limit = profile.thresholds["file_lines"]
    assert (limit.warn, limit.block) == (500, 800)
    assert profile.size_paths == ("src/c5t",)
    check = gate.file_size_check(profile, paths.repo_root())
    assert check.status == "warn", check.details
