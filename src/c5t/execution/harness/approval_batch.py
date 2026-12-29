"""Batch approvals: one key touch OKs several plans; each run's OK points at the signed batch.

The owner approves rarely: they pick the plans that wait, touches the key once, and every one of
them gets its OK. The batch file lists each run folder and the sha256 of its plan.md at that
moment, plus who approved and when. Its signature is checked again every time a run asks
whether it may start, so a changed plan, a changed batch file or an unregistered key takes
the OK away.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical, sha256_bytes, sha256_file
from c5t.core.run_folder import RunError, RunFolder

from . import diagrams
from .approval_key import ApprovalError, Signer

KIND = "c5t-approval-batch"


def _entry(run: RunFolder) -> dict[str, Any]:
    if run.state()["state"] != "planned":
        raise RunError(f"{run.path.name}: only a plan in state 'planned' can be OK'd")
    return {
        "run": str(run.path.resolve()),
        "plan_sha256": str(sha256_file(run.path / "plan.md")),
        "diagrams": diagrams.for_ok(run),
    }


def approve(runs: list[RunFolder], by: str, signer: Signer, batch_dir: Path) -> dict[str, Any]:
    """Sign one batch for all `runs` (one touch), then write each run's OK."""
    if not by.strip():
        raise RunError("say who OKs the plans")
    if not runs:
        raise RunError("no plans to OK")
    plans = [_entry(run) for run in runs]
    ts = datetime.now(UTC).isoformat(timespec="seconds")
    body = canonical({"kind": KIND, "by": by, "ts": ts, "plans": plans}) + b"\n"
    batch_dir.mkdir(parents=True, exist_ok=True)
    batch = batch_dir / f"batch-{ts[:19].replace(':', '')}-{sha256_bytes(body)[7:15]}.json"
    batch.write_bytes(body)
    signed_by = signer.verify(batch, signer.sign(batch))
    for run, plan in zip(runs, plans, strict=True):
        record = {
            **plan,
            "by": by,
            "ts": ts,
            "batch": str(batch),
            "batch_sha256": sha256_bytes(body),
        }
        record["signed_by"] = signed_by
        (run.path / "plan_ok.json").write_bytes(canonical(record) + b"\n")
        run.move("plan_ok", by=by, plan_sha256=plan["plan_sha256"], signed_by=signed_by)
    return {"ok": True, "batch": str(batch), "signed_by": signed_by, "plans": len(plans)}


def check(run: RunFolder, record: dict[str, Any], signer: Signer) -> tuple[bool, str]:
    """Is this run's OK still backed by a good signed batch? (True, "") or (False, why)."""
    batch = Path(str(record.get("batch", "")))
    try:
        body = batch.read_bytes()
        if sha256_bytes(body) != record.get("batch_sha256"):
            return False, "PLAN_NOT_OK: the batch file changed after signing"
        signer.verify(batch, batch.with_name(batch.name + ".sig"))
        plans = json.loads(body)["plans"]
    except (OSError, ValueError, KeyError, ApprovalError) as exc:
        return False, f"PLAN_NOT_OK: no good key signature ({exc})"
    return _same_plan(run, plans)


def _same_plan(run: RunFolder, plans: list[dict[str, Any]]) -> tuple[bool, str]:
    """The batch names this run with the plan.md (and diagrams.json) it has now.

    Fixed 2026-12-26: entries also carry the diagrams record, so a whole-entry comparison never
    matched; the cloud tests had skipped for want of ssh-keygen and hid it."""
    entry = next((p for p in plans if p.get("run") == str(run.path.resolve())), None)
    if entry is None or entry.get("plan_sha256") != str(sha256_file(run.path / "plan.md")):
        return False, "PLAN_NOT_OK: plan.md changed after the OK"
    drawn = run.path / diagrams.FILE
    signed = (entry.get("diagrams") or {}).get("diagrams_sha256")
    if signed and drawn.is_file() and signed != str(sha256_file(drawn)):
        return False, "PLAN_NOT_OK: the plan's diagrams changed after the OK"
    return True, ""
