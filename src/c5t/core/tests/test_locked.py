"""Tests the shared lock helpers: tagged hashes, strict JSON, and a file against its lock."""

from __future__ import annotations

import hashlib

import pytest

from c5t.core import locked


def test_tagged_hashes_match_hashlib(tmp_path) -> None:
    path = tmp_path / "a.txt"
    path.write_bytes(b"abc")
    want = "sha256:" + hashlib.sha256(b"abc").hexdigest()
    assert locked.tagged_bytes(b"abc") == locked.tagged_text("abc") == want
    assert locked.sha256_file(path) == want


def test_strict_json_sorts_and_refuses_nan() -> None:
    assert locked.strict_json({"b": 1, "a": 2.5}) == '{"a":2.5,"b":1}'
    with pytest.raises(ValueError):
        locked.strict_json({"x": float("nan")})


def test_lock_states(tmp_path) -> None:
    path = tmp_path / "case.json"
    path.write_text("{}")
    digest = locked.sha256_file(path)
    states = [
        locked.check_lock("ok", path, {"ok": digest}),
        locked.check_lock("changed", path, {"changed": "sha256:00"}),
        locked.check_lock("missing", path, {}),
    ]
    assert [s.state for s in states] == ["ok", "changed", "missing"]
    assert locked.named(states, "changed") == ["changed"]
    assert states[1].to_dict() == {"actual": digest, "locked": "sha256:00", "state": "changed"}
    assert locked.mismatch(path, digest.removeprefix("sha256:")) == ""
    assert "no locked sha256" in locked.mismatch(path, "")
    assert "the lock says" in locked.mismatch(path, "sha256:00")
