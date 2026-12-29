"""Builds one call record in the shared c5t.call.v1 shape that every model call writes.

The gateway, the recording proxy and the harness bridges all write this same shape, so the
judge and Anexo A read one format. A record holds hashes, never prompt or answer text, and
never a key. `detail` carries what only one writer knows (gateway route, bridge receipt).
"""

from __future__ import annotations

from typing import Any

SCHEMA = "c5t.call.v1"
SOURCES = ("gateway", "proxy", "bridge")
KINDS = ("turn", "route", "proxy", "run")
ROLES = ("author", "reviewer", "router", "helper")
USAGE_SOURCES = ("proxy", "cli", "none")
STATUSES = (
    "OK",
    "FAILED",
    "TIMED_OUT",
    "SCOPE_VIOLATION",
    "NOT_INSTALLED",
    "NOT_SIGNED_IN",
    "HOOK_MISSING",
    "INDETERMINATE",
)
TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")
ERROR_MAX = 300


def usage(source: str = "none", **tokens: int | None) -> dict[str, Any]:
    """Token counts as the writer saw them; `source` says who counted (proxy, cli or none)."""
    if source not in USAGE_SOURCES:
        raise ValueError(f"usage source must be one of {USAGE_SOURCES}")
    unknown = set(tokens) - set(TOKEN_FIELDS)
    if unknown:
        raise ValueError(f"unknown token fields: {sorted(unknown)}")
    out: dict[str, Any] = {name: _count(tokens.get(name)) for name in TOKEN_FIELDS}
    out["source"] = source if any(v is not None for v in out.values()) else "none"
    return out


def _count(value: int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"token count must be a whole number >= 0, got {value!r}")
    return value


def short_error(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= ERROR_MAX else text[: ERROR_MAX - 3] + "..."


def build(
    *,
    source: str,
    kind: str,
    agent: str,
    status: str,
    request_sha256: str,
    response_sha256: str | None = None,
    model_requested: str | None = None,
    model_reported: str | None = None,
    role: str | None = None,
    run_id: str | None = None,
    intent_id: str | None = None,
    usage_counts: dict[str, Any] | None = None,
    error: str = "",
    exit_code: int | None = None,
    latency_ms: int | None = None,
    commit: str | None = None,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One record without the chain fields (schema, id, ts, prev_sha256): the log adds those."""
    _one_of("source", source, SOURCES)
    _one_of("kind", kind, KINDS)
    _one_of("status", status, STATUSES)
    if role is not None:
        _one_of("role", role, ROLES)
    if not agent:
        raise ValueError("agent must name who did the work (e.g. pi, codex, router)")
    return {
        "source": source,
        "kind": kind,
        "agent": agent,
        "role": role,
        "run_id": run_id,
        "intent_id": intent_id,
        "model": {"requested": model_requested, "reported": model_reported},
        "usage": usage_counts if usage_counts is not None else usage(),
        "request_sha256": request_sha256,
        "response_sha256": response_sha256,
        "status": status,
        "error": short_error(error),
        "exit_code": exit_code,
        "latency_ms": latency_ms,
        "commit": commit,
        "detail": detail or {},
    }


def _one_of(name: str, value: str, allowed: tuple[str, ...]) -> None:
    if value not in allowed:
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}")
