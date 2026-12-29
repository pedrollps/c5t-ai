"""Tests for token totals: grouping, unknown counts kept apart, several logs."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.core import call_record, tokens
from c5t.core.call_log import CallLog


def _line(agent: str, model: str | None, usage: dict, intent: str | None = None) -> dict:
    return call_record.build(
        source="bridge",
        kind="run",
        agent=agent,
        status="OK",
        request_sha256="a" * 64,
        model_requested=model,
        intent_id=intent,
        usage_counts=usage,
        role="author",
    )


def test_totals_by_agent_keep_unknown_calls_apart(tmp_path: Path) -> None:
    one, two = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    CallLog(one).append(
        _line("pi", "m1", call_record.usage("cli", input_tokens=100, output_tokens=7))
    )
    CallLog(one).append(_line("pi", "m1", call_record.usage()))
    CallLog(two).append(_line("codex", "m2", call_record.usage("cli", output_tokens=3)))
    out = tokens.from_files([one, two], "agent")
    assert out["pi"]["calls"] == 2 and out["pi"]["calls_without_usage"] == 1
    assert out["pi"]["input_tokens"] == 100 and out["codex"]["output_tokens"] == 3


def test_other_groupings() -> None:
    lines = [
        _line("pi", None, call_record.usage("proxy", input_tokens=1), intent="I-1"),
        _line("pi", "m1", call_record.usage("proxy", input_tokens=2)),
    ]
    assert set(tokens.totals(lines, "model")) == {"(unknown)", "m1"}
    assert tokens.totals(lines, "intent")["I-1"]["input_tokens"] == 1
    assert tokens.totals(lines, "intent")["(none)"]["input_tokens"] == 2
    assert tokens.totals(lines, "role")["author"]["calls"] == 2
    with pytest.raises(ValueError, match="group"):
        tokens.totals(lines, "colour")
