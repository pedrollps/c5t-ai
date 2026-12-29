"""Tests for handoff envelopes: idempotency, time to live, scrubbing, tamper check."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from c5t.memory.store import handoff
from c5t.memory.store.handoff import Envelope, HandoffError


def _wish(**kw) -> Envelope:
    base = {
        "kind": "WISHLIST",
        "intent_id": "I-1",
        "from_agent": "pi",
        "text": "need the clutch map",
        "wish": "the measured clutch map for v5.4",
        "idempotency_key": "clutch-map",
    }
    return Envelope(**{**base, **kw})


def test_same_key_writes_once(tmp_path: Path) -> None:
    first, new = handoff.write(tmp_path, _wish())
    again, new_again = handoff.write(tmp_path, _wish(text="said differently"))
    assert new and not new_again and again.text == first.text
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_secrets_are_scrubbed_before_writing(tmp_path: Path) -> None:
    env, _ = handoff.write(tmp_path, _wish(text="use ghp_" + "a" * 36))
    raw = next(tmp_path.glob("*.json")).read_text("utf-8")
    assert "ghp_" not in raw and env.scrubbed == ["github-token"]


def test_expired_envelopes_are_not_open(tmp_path: Path) -> None:
    old = (datetime.now(UTC) - timedelta(hours=2)).isoformat(timespec="seconds")
    handoff.write(tmp_path, _wish(ttl_seconds=3600, created=old))
    handoff.write(tmp_path, _wish(idempotency_key="other"))
    open_now = handoff.open_envelopes(tmp_path)
    assert [e.idempotency_key for e in open_now] == ["other"]
    assert handoff.open_envelopes(tmp_path, "I-2") == []
    assert handoff.open_envelopes(tmp_path / "none") == []


def test_tampered_file_is_refused_and_skipped(tmp_path: Path) -> None:
    env, _ = handoff.write(tmp_path, _wish())
    path = tmp_path / f"{env.id}.json"
    data = json.loads(path.read_text("utf-8"))
    data["intent_id"] = "I-2"
    path.write_text(json.dumps(data))
    with pytest.raises(HandoffError, match="id does not match"):
        handoff.load(path)
    assert handoff.open_envelopes(tmp_path) == []
    (tmp_path / "junk.json").write_text("x")
    assert handoff.open_envelopes(tmp_path) == []


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"kind": "NOTE"}, "kind"),
        ({"idempotency_key": " "}, "required"),
        ({"text": ""}, "empty"),
        ({"wish": ""}, "wished"),
        ({"ttl_seconds": 0}, "ttl"),
        ({"kind": "BREAKER_TRIP"}, "tries"),
    ],
)
def test_bad_envelopes(tmp_path: Path, change: dict, why: str) -> None:
    with pytest.raises(HandoffError, match=why):
        handoff.write(tmp_path, _wish(**change))


def test_breaker_trip_envelope(tmp_path: Path) -> None:
    tried = [{"seq": n, "outcome": "fail", "diff_sha256": str(n) * 64} for n in (1, 2, 3)]
    env, new = handoff.write(tmp_path, handoff.breaker_trip("I-1", "pi", tried))
    assert new and env.kind == "BREAKER_TRIP" and "3 failed" in env.text
    assert handoff.write(tmp_path, handoff.breaker_trip("I-1", "pi", tried))[1] is False
