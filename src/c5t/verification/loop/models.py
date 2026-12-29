"""Typed rows for the C5T operational schema."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from typing import Any, Protocol, cast


class RowLike(Protocol):
    def keys(self) -> Iterable[str]: ...

    def __getitem__(self, key: str) -> Any: ...


def _from_row[T](cls: type[T], row: RowLike) -> T:
    names = {field.name for field in fields(cast(Any, cls))}
    keys = row.keys()
    values = {key: row[key] for key in keys if key in names}
    return cls(**values)


@dataclass(frozen=True)
class Plan:
    plan_id: str
    project: str
    status: str
    spec_path: str
    created_at: str
    approved_at: str | None = None

    @classmethod
    def from_row(cls, row: RowLike) -> Plan:
        return _from_row(cls, row)


@dataclass(frozen=True)
class Run:
    run_id: str
    ts_start: str
    project: str
    mode: str
    harness: str
    model: str
    status: str
    host: str
    data_class: str = "INTERNAL"
    ts_end: str | None = None
    plan_id: str | None = None
    worktree: str | None = None
    commit_sha: str | None = None
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0

    @classmethod
    def from_row(cls, row: RowLike) -> Run:
        return _from_row(cls, row)


@dataclass(frozen=True)
class Event:
    event_id: int | None
    run_id: str | None
    ts: str
    kind: str
    actor: str
    data_class: str = "INTERNAL"
    payload_json: str = "{}"

    @classmethod
    def from_row(cls, row: RowLike) -> Event:
        return _from_row(cls, row)


@dataclass(frozen=True)
class Grant:
    grant_id: str
    ts: str
    run_id: str | None
    project: str
    tier: str
    action_hash: str
    nonce: str
    ttl_s: int
    state: str = "pending"
    approved_by: str | None = None
    approved_at: str | None = None
    channel: str | None = None
    reason: str | None = None

    @classmethod
    def from_row(cls, row: RowLike) -> Grant:
        return _from_row(cls, row)


@dataclass(frozen=True)
class LLMCall:
    call_id: int | None
    run_id: str | None
    ts: str
    provider: str
    model: str
    billing_mode: str
    data_class: str = "INTERNAL"
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    quota_hit: int = 0

    @classmethod
    def from_row(cls, row: RowLike) -> LLMCall:
        return _from_row(cls, row)


@dataclass(frozen=True)
class GateResult:
    gate_id: int | None
    run_id: str | None
    ts: str
    gate: str
    track: str
    passed: int
    value: float | None = None
    threshold: float | None = None
    details_json: str | None = None

    @classmethod
    def from_row(cls, row: RowLike) -> GateResult:
        return _from_row(cls, row)


@dataclass(frozen=True)
class Fallback:
    fb_id: str
    created_at: str
    reason: str
    reviewed_by: str | None = None
    approved_by: str | None = None
    expires_at: str | None = None

    @classmethod
    def from_row(cls, row: RowLike) -> Fallback:
        return _from_row(cls, row)
