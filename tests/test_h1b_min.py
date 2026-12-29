"""Test h1b min, including merge timeout scales per commit."""

from pathlib import Path

from c5t.core.process import run_tool
from c5t.verification.loop.intent import (
    MERGEABLE_KINDS,
    _kind_violation,  # pyright: ignore[reportPrivateUsage]
    _merge_timeout_s,  # pyright: ignore[reportPrivateUsage]
)  # pyright: ignore[reportPrivateUsage]
from c5t.verification.loop.judge_launcher import (  # pyright: ignore[reportPrivateUsage]
    JUDGE_TIMEOUT_S,
    _request_timeout,
)


def test_merge_timeout_scales_per_commit() -> None:
    assert _merge_timeout_s(1) >= 2 * 180
    assert _merge_timeout_s(3) > _merge_timeout_s(1)


def test_merge_timeout_has_cap() -> None:
    assert _merge_timeout_s(1000) == 3600


def test_spike_is_not_mergeable() -> None:
    assert "spike" not in MERGEABLE_KINDS
    assert {"fix", "feature", "refactor", "chore"} <= MERGEABLE_KINDS


def test_request_timeout_is_bounded() -> None:
    assert _request_timeout({"timeout_s": 9999}) == 3600
    assert _request_timeout({"timeout_s": "bad"}) == JUDGE_TIMEOUT_S
    assert _request_timeout({}) == JUDGE_TIMEOUT_S


def test_spike_is_rejected_at_commit_level() -> None:
    assert _kind_violation("spike") == "kind spike is not mergeable"
    assert _kind_violation("fix") is None


def test_invalid_base_returns_denial(tmp_path: Path) -> None:
    import sqlite3

    from c5t.verification.loop import intent as intent_module  # pyright: ignore[reportPrivateUsage]

    repo = tmp_path / "repo"
    repo.mkdir()
    run_tool(["git", "init"], cwd=repo, check=True, capture_output=True)
    conn = sqlite3.connect(tmp_path / "c5t.db")
    try:
        result = intent_module._merge_check_via_launcher(  # pyright: ignore[reportPrivateUsage]
            conn, repo, "no-such-base", None
        )
    finally:
        conn.close()
    assert result.allowed is False
    assert "base invalid" in result.reason
