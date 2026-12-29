"""Writes the shared c5t.call.v1 line for one bridge run, pointing at its receipt.json.

The bridge's own receipt (c5t.harness.run.v1) keeps every detail of the run; this line puts
the run into the same call log the gateway and the proxy write, so the judge, Anexo A and the
token totals read one format. Token counts here come from the tool's own report (source cli).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from c5t.core import call_record
from c5t.core.call_log import CallLog
from c5t.core.hashing import sha256_file
from c5t.core.lock import LockTimeout

from .contract import Task

RUN_SCHEMA = "c5t.harness.run.v1"


def build(task: Task, rec: dict[str, Any], receipt_path: Path) -> dict[str, Any]:
    usage = rec.get("usage") or {}
    model = rec.get("model") or {}
    hashes = rec.get("sha256") or {}
    return call_record.build(
        source="bridge",
        kind="run",
        agent=str(rec["harness"]),
        role=task.role,
        run_id=task.run_id,
        intent_id=task.intent_id,
        status=str(rec["status"]),
        request_sha256=str(hashes["prompt"]),
        response_sha256=hashes.get("answer") if rec["status"] == "OK" else None,
        model_requested=model.get("requested"),
        model_reported=model.get("reported"),
        usage_counts=call_record.usage("cli", **usage),
        error=str(rec.get("error") or ""),
        exit_code=rec.get("exit_code"),
        latency_ms=rec.get("latency_ms"),
        commit=rec.get("workdir_commit"),
        detail={
            "receipt": str(receipt_path),
            "receipt_schema": RUN_SCHEMA,
            "receipt_sha256": sha256_file(receipt_path),
            "mode": rec.get("mode"),
            "session_id": rec.get("session_id"),
        },
    )


def append(task: Task, rec: dict[str, Any], receipt_path: Path) -> str:
    """Append the line; returns a problem text instead of raising, so a run never crashes."""
    try:
        CallLog(task.calls_path).append(build(task, rec, receipt_path))
    except (OSError, LockTimeout, ValueError, KeyError) as exc:
        return f"call log not written: {type(exc).__name__}: {exc}"
    return ""
