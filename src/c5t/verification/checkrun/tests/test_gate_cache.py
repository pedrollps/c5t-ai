"""The gate cache: keys follow the bytes, the tool and the advisory database, never a guess."""

from __future__ import annotations

from pathlib import Path

from c5t.verification.checkrun import gate_cache


def test_digest_follows_names_and_bytes(tmp_path: Path) -> None:
    a = tmp_path / "a.py"
    a.write_text("x = 1\n")
    first = gate_cache.digest(gate_cache.hashes([a]), tmp_path)
    a.write_text("x = 2\n")
    assert gate_cache.digest(gate_cache.hashes([a]), tmp_path) != first
    b = tmp_path / "b.py"
    a.rename(b)
    assert gate_cache.digest(gate_cache.hashes([b]), tmp_path) != first


def test_files_leave_out_caches(tmp_path: Path) -> None:
    for rel in ("src/a.py", "src/__pycache__/a.pyc", "src/rs/target/x", "src/.ruff_cache/y"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    assert [p.name for p in gate_cache.files(tmp_path / "src", tmp_path)] == ["a.py"]


def test_key_ignores_where_the_repo_is(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    argv = ["cargo", "fmt", "--manifest-path"]
    assert gate_cache.key([*argv, str(one / "C")], one, "h") == gate_cache.key(
        [*argv, str(two / "C")], two, "h"
    )
    assert gate_cache.key([*argv, "x"], one, "h") != gate_cache.key([*argv, "x"], one, "other")


def test_advisories_follow_the_database_commit(tmp_path: Path) -> None:
    assert gate_cache.advisories(tmp_path) == ""
    refs = tmp_path / "advisory-db-1" / ".git" / "refs" / "heads"
    refs.mkdir(parents=True)
    (refs / "main").write_text("aaa\n")
    first = gate_cache.advisories(tmp_path)
    (refs / "main").write_text("bbb\n")
    assert first and gate_cache.advisories(tmp_path) != first


def test_off_and_unreadable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("C5T_GATE_CACHE", "0")
    assert not gate_cache.Cache().on
    bad = tmp_path / "c.json"
    bad.write_text("not json")
    monkeypatch.setenv("C5T_GATE_CACHE", str(bad))
    cache = gate_cache.Cache()
    assert cache.on and cache.passed("k") == ""
    cache.keep("steps", "k")
    cache.save()
    assert gate_cache.Cache().passed("k")
