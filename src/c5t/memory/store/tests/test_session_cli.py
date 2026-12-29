"""Tests for the c5t-session command line, end to end on a temporary store."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.memory.store.session_cli import main, run


@pytest.fixture
def cfg(tmp_path: Path) -> str:
    path = tmp_path / "memory.toml"
    path.write_text('[memory]\ndb = "m.db"\nreceipts = "r.jsonl"\n')
    return str(path)


def test_tries_brake_handoff_and_reset(tmp_path: Path, cfg: str) -> None:
    hand = str(tmp_path / "handoffs")
    error = tmp_path / "err.txt"
    error.write_text("overshoot 9.1 > 8.0")
    for n in range(3):
        diff = tmp_path / f"d{n}.diff"
        diff.write_text(f"-kp=2\n+kp={n + 3}\n")
        out, code = run(
            [
                "--config",
                cfg,
                "--handoffs",
                hand,
                "record",
                "--intent",
                "I-1",
                "--diff-file",
                str(diff),
                "--outcome",
                "fail",
                "--error-file",
                str(error),
            ]
        )
    assert code == 1 and out["brake_on"] and out["breaker_trip"]["new"]
    out, code = run(["--config", cfg, "check", "--intent", "I-1", "--diff-file", str(diff)])
    assert code == 1 and out["reason"].startswith("BREAKER")
    out, code = run(["handoffs", "--dir", hand])
    assert code == 0 and out["open"][0]["kind"] == "BREAKER_TRIP"
    out, code = run(["--config", cfg, "reset", "--intent", "I-1", "--by", "model", "--reason", "x"])
    assert code == 2
    out, code = run(
        ["--config", cfg, "reset", "--intent", "I-1", "--by", "owner", "--reason", "new plan"]
    )
    assert code == 0 and out["brake_on"] is False
    out, code = run(["--config", cfg, "history", "--intent", "I-1"])
    assert len(out["tries"]) == 3


def test_assemble_import_stale_recheck(tmp_path: Path, cfg: str) -> None:
    (tmp_path / "r.py").write_text("def kp():\n    return 2\n")
    old = tmp_path / "old.jsonl"
    old.write_text(json.dumps({"error": "boom 1", "diff": "+x"}) + "\n")
    out, code = run(["--config", cfg, "import", str(old)])
    assert code == 0 and len(out["added"]) == 1
    out, code = run(
        [
            "--config",
            cfg,
            "assemble",
            "--scope",
            "s",
            "--intent",
            "I-1",
            "--symbol",
            "r.py:kp",
            "--root",
            str(tmp_path),
        ]
    )
    assert code == 0 and "def kp" in out["text"] and len(out["context_hash"]) == 64
    out, code = run(["--config", cfg, "stale-git", "--root", str(tmp_path)])
    assert code == 0 and out["stale"] == []
    out, code = run(["--config", cfg, "recheck", "--root", str(tmp_path)])
    assert code == 0 and out["rechecked"] == []


def test_errors(tmp_path: Path, cfg: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["history", "--intent", "I"])[1] == 2
    assert (
        run(["--config", cfg, "assemble", "--scope", "s", "--intent", "I", "--symbol", "nocolon"])[
            1
        ]
        == 2
    )
    assert (
        main(["--config", cfg, "check", "--intent", "I", "--diff-file", str(tmp_path / "missing")])
        == 2
    )
    assert "error" in json.loads(capsys.readouterr().out)
