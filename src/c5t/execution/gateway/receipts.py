"""Turns gateway decisions, worker runs and proxy calls into shared c5t.call.v1 records.

The log itself (chain, lock, verify) is c5t.core.call_log, the same one the harness bridges
write, so the judge reads one format. Records hold hashes only, never prompt or answer text.
"""

from __future__ import annotations

from typing import Any

from c5t.core import call_record
from c5t.core.call_log import GENESIS, CallLog, verify
from c5t.core.git import head as git_commit

from .router import RouterAnswer
from .routing import Decision
from .workers import RunResult

__all__ = ["GENESIS", "ReceiptLog", "decision_record", "git_commit", "proxy_record", "verify"]

ReceiptLog = CallLog


def _role(kind: str, decision: Decision) -> str:
    if kind == "route":
        return "router"
    if decision.kind == "helper":
        return "helper"
    return "reviewer" if decision.source == "review" else "author"


def _status(run: RunResult | None) -> str:
    if run is None or run.ok:
        return "OK"
    return "TIMED_OUT" if run.timed_out else "FAILED"


def decision_record(
    kind: str,
    decision: Decision,
    *,
    agent: str,
    request_sha256: str,
    response_sha256: str | None,
    answer: RouterAnswer | None,
    run: RunResult | None,
    router_model: str,
    usage_counts: dict[str, Any] | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """A `turn` (worker or helper ran) or `route` (decision only) record."""
    detail = {
        "turn_key": decision.turn_key,
        "route": decision.record(),
        "router": answer.record(router_model) if answer else None,
        "worker": run.record(agent) if run else None,
    }
    return call_record.build(
        source="gateway",
        kind=kind,
        agent=agent,
        role=_role(kind, decision),
        status=_status(run),
        request_sha256=request_sha256,
        response_sha256=response_sha256,
        model_requested=decision.model,
        model_reported=run.model_reported if run else None,
        usage_counts=usage_counts if usage_counts is not None else (run.usage if run else None),
        error=run.error if run else "",
        exit_code=run.exit_code if run else None,
        latency_ms=run.latency_ms if run else None,
        commit=commit,
        detail=detail,
    )


def proxy_record(
    *,
    model: str,
    request_sha256: str,
    response_sha256: str | None,
    http_status: int,
    error: str,
    latency_ms: int,
    usage_counts: dict[str, Any],
) -> dict[str, Any]:
    """One call relayed as is to an OpenAI-format server (today: llama-server)."""
    failed = bool(error) or http_status >= 400
    return call_record.build(
        source="proxy",
        kind="proxy",
        agent=model,
        role="router",
        status="FAILED" if failed else "OK",
        request_sha256=request_sha256,
        response_sha256=response_sha256,
        model_requested=model,
        usage_counts=usage_counts,
        error=error or (f"upstream_http_{http_status}" if failed else ""),
        latency_ms=latency_ms,
        detail={"upstream": {"path": "/chat/completions", "status": http_status}},
    )
