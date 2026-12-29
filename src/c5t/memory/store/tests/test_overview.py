"""Tests for `c5t-session overview`: brake per intent and the dead-end list the ops screen reads."""

from __future__ import annotations

from pathlib import Path

from c5t.memory.store.session_cli import run


def _write(tmp_path: Path, name: str, text: str) -> str:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _filled(tmp_path: Path) -> str:
    """A store with a tripped brake on I-1, a passing try on I-2 and one imported dead end."""
    cfg = _write(tmp_path, "memory.toml", '[memory]\ndb = "m.db"\nreceipts = "r.jsonl"\n')
    err = _write(tmp_path, "err.txt", "overshoot 9.1 > 8.0")
    for n in range(3):
        diff = _write(tmp_path, f"d{n}.diff", f"-kp=2\n+kp={n + 3}\n")
        run(
            [
                "--config",
                cfg,
                "record",
                "--intent",
                "I-1",
                "--diff-file",
                diff,
                "--outcome",
                "fail",
                "--error-file",
                err,
            ]
        )
    ok = _write(tmp_path, "ok.diff", "-a\n+b\n")
    run(["--config", cfg, "record", "--intent", "I-2", "--diff-file", ok, "--outcome", "pass"])
    old = _write(
        tmp_path,
        "old.jsonl",
        '{"error": "nan in solver", "diff": "-x\\n+y\\n", "source_id": "s1"}\n',
    )
    run(["--config", cfg, "import", old])
    return cfg


def test_overview_lists_brake_and_dead_ends(tmp_path: Path) -> None:
    cfg = _filled(tmp_path)
    out, code = run(["--config", cfg, "overview"])
    assert code == 0
    assert out["schema"] == "c5t.overview.v1"
    assert out["brake_at"] == 3
    one, two = out["intents"]
    assert one == {
        **one,
        "intent_id": "I-1",
        "tries": 3,
        "fails": 3,
        "brake_on": True,
        "last_reset": None,
    }
    assert two["brake_on"] is False and two["fails"] == 0
    assert len(out["dead_ends"]) == 1
    dead = out["dead_ends"][0]
    assert dead["status"] == "unverified" and dead["source"] == "import" and dead["live"]


def test_overview_after_reset(tmp_path: Path) -> None:
    cfg = _filled(tmp_path)
    run(["--config", cfg, "reset", "--intent", "I-1", "--by", "owner", "--reason", "new idea"])
    after, _ = run(["--config", cfg, "overview"])
    first = after["intents"][0]
    assert first["brake_on"] is False and first["fails_since_reset"] == 0
    assert first["last_reset"]["by"] == "owner"


def test_overview_empty_store(tmp_path: Path) -> None:
    cfg = _write(tmp_path, "memory.toml", '[memory]\ndb = "m.db"\nreceipts = "r.jsonl"\n')
    out, code = run(["--config", cfg, "overview"])
    assert code == 0
    assert out["intents"] == [] and out["dead_ends"] == []
