"""Tests for building call records: allowed values, usage counts, short errors."""

from __future__ import annotations

import pytest

from c5t.core import call_record


def test_usage_marks_source_none_when_nothing_counted() -> None:
    assert call_record.usage("proxy")["source"] == "none"
    counted = call_record.usage("cli", output_tokens=5)
    assert counted["source"] == "cli" and counted["output_tokens"] == 5
    assert counted["input_tokens"] is None


@pytest.mark.parametrize("bad", [-1, 1.5, True, "3"])
def test_usage_refuses_bad_counts(bad: object) -> None:
    with pytest.raises(ValueError, match="whole number"):
        call_record.usage("proxy", input_tokens=bad)  # type: ignore[arg-type]


def test_usage_refuses_unknown_fields_and_sources() -> None:
    with pytest.raises(ValueError, match="unknown token"):
        call_record.usage("proxy", total=3)
    with pytest.raises(ValueError, match="usage source"):
        call_record.usage("guess")


@pytest.mark.parametrize(
    ("field", "value"),
    [("source", "x"), ("kind", "x"), ("status", "ok"), ("role", "boss")],
)
def test_build_refuses_unknown_values(field: str, value: str) -> None:
    kwargs = {
        "source": "bridge",
        "kind": "run",
        "agent": "codex",
        "status": "OK",
        "request_sha256": "a" * 64,
        field: value,
    }
    with pytest.raises(ValueError, match=field):
        call_record.build(**kwargs)  # type: ignore[arg-type]


def test_build_needs_an_agent() -> None:
    with pytest.raises(ValueError, match="agent"):
        call_record.build(
            source="bridge", kind="run", agent="", status="OK", request_sha256="a" * 64
        )


def test_errors_are_one_short_line() -> None:
    text = "boom\n" * 200
    out = call_record.short_error(text)
    assert "\n" not in out and len(out) <= call_record.ERROR_MAX and out.endswith("...")
