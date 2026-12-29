"""Writes and reads handoff envelopes (WISHLIST, BREAKER_TRIP) that pass work between sessions.

A WISHLIST says what a session needs and couldn't get; a BREAKER_TRIP says an intent hit its
3 failed tries, with every try. Each envelope has an idempotency_key (writing it twice gives
the same file, never a second one) and a ttl_seconds after which it no longer counts as open.
Text is scrubbed of secrets before it is written. One JSON file per envelope.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical, sha256_bytes

from .scrubber import scrub

SCHEMA = "c5t.handoff.v1"
KINDS = ("WISHLIST", "BREAKER_TRIP")
DEFAULT_TTL_S = 7 * 24 * 3600


class HandoffError(ValueError):
    """An envelope is malformed."""


@dataclass(frozen=True)
class Envelope:
    kind: str
    intent_id: str
    from_agent: str
    text: str
    idempotency_key: str
    tried: list[dict[str, Any]] = field(default_factory=list)
    wish: str = ""
    ttl_seconds: int = DEFAULT_TTL_S
    created: str = ""
    scrubbed: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        key = canonical([SCHEMA, self.kind, self.intent_id, self.idempotency_key])
        return sha256_bytes(key)[:24]

    def expired(self, now: datetime | None = None) -> bool:
        made = datetime.fromisoformat(self.created)
        return (now or datetime.now(UTC)) >= made + timedelta(seconds=self.ttl_seconds)

    def to_dict(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "id": self.id, **asdict(self)}


def _problem(env: Envelope) -> str:
    rules = (
        (env.kind not in KINDS, f"kind must be one of {KINDS}"),
        (
            not (env.intent_id and env.from_agent and env.idempotency_key.strip()),
            "intent_id, from_agent and idempotency_key are required",
        ),
        (not env.text.strip(), "empty text"),
        (env.kind == "WISHLIST" and not env.wish.strip(), "a WISHLIST says what is wished for"),
        (env.kind == "BREAKER_TRIP" and not env.tried, "a BREAKER_TRIP carries the tries"),
        (env.ttl_seconds <= 0, "ttl_seconds must be positive"),
    )
    return next((why for broken, why in rules if broken), "")


def _check(env: Envelope) -> None:
    problem = _problem(env)
    if problem:
        raise HandoffError(problem)


def write(folder: Path, env: Envelope) -> tuple[Envelope, bool]:
    """(envelope as stored, True if new). The same idempotency key returns the stored one."""
    _check(env)
    path = folder / f"{env.id}.json"
    if path.is_file():
        return load(path), False
    text, wish = scrub(env.text, None), scrub(env.wish, None)
    stored = Envelope(
        **{
            **asdict(env),
            "text": text.text,
            "wish": wish.text,
            "created": env.created or datetime.now(UTC).isoformat(timespec="seconds"),
            "scrubbed": [*text.found, *wish.found],
        }
    )
    folder.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(stored.to_dict()) + b"\n")
    return stored, True


def load(path: Path) -> Envelope:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise HandoffError(f"{path.name}: unreadable: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise HandoffError(f"{path.name}: not a {SCHEMA} envelope")
    data.pop("schema")
    stated = data.pop("id", None)
    env = Envelope(**data)
    if stated != env.id:
        raise HandoffError(f"{path.name}: id does not match its content")
    return env


def open_envelopes(folder: Path, intent_id: str | None = None) -> list[Envelope]:
    """Envelopes not yet expired, oldest first; unreadable files are skipped."""
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            env = load(path)
        except (HandoffError, TypeError):
            continue
        if not env.expired() and (intent_id is None or env.intent_id == intent_id):
            out.append(env)
    return sorted(out, key=lambda e: (e.created, e.id))


def breaker_trip(intent_id: str, from_agent: str, tried: list[dict[str, Any]]) -> Envelope:
    """The envelope a tripped brake leaves for the next session and for the owner."""
    last = tried[-1]["seq"] if tried else 0
    return Envelope(
        kind="BREAKER_TRIP",
        intent_id=intent_id,
        from_agent=from_agent,
        text=f"{len([t for t in tried if t.get('outcome') == 'fail'])} failed tries; brake on",
        idempotency_key=f"brake-{intent_id}-{last}",
        tried=tried,
    )
