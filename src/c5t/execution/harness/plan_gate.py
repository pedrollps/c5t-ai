"""The plan-OK step: code turns write only after the owner OKs the exact plan; read-only turns run.

- A code turn (write mode) needs plan_ok.json in the run folder whose plan hash matches
  plan.md now. Changing plan.md after the OK takes the OK away.
- An ask or brainstorm turn is read-only, so it always runs, with no OK and whatever the
  router's confidence (the owner, 2026-12-25: talk and brainstorm freely before a plan). Before
  that, a read-only turn ran alone only at confidence 0.90 or more.
- A plan with views is checked and drawn by herdr-architect first (diagrams.py); a plan whose
  diagrams have errors can't be OK'd, and the OK records the diagrams' hash.
- The OK is written only by `c5t-harness plan ok`, which the Herdr button runs for the owner. An
  agent can't write it: the shim's guard denies any call that touches .c5t/ or names the
  command, and a tool never approves its own plan.
- Once an approval key is registered, a name alone no longer counts: the OK must come from a
  signed batch (`c5t-harness plan sign`, one key touch for several plans), checked each time.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from c5t.core.hashing import canonical, sha256_file
from c5t.core.run_folder import RunError, RunFolder

from . import approval_batch, diagrams
from .approval_key import keys_file
from .approval_methods import AnyRegistered, any_registered

KINDS = ("code", "ask", "brainstorm")
OK_FILE = "plan_ok.json"


def set_plan(run: RunFolder, text: str) -> str:
    """Write plan.md; any earlier OK no longer counts. Returns the plan's sha256."""
    if not text.strip():
        raise RunError("empty plan")
    (run.path / OK_FILE).unlink(missing_ok=True)
    (run.path / "plan.md").write_text(text, encoding="utf-8", newline="\n")
    digest = str(sha256_file(run.path / "plan.md"))
    run.move("planned", plan_sha256=digest)
    diagrams.prepare(run)
    return digest


def approve(run: RunFolder, by: str) -> dict[str, Any]:
    """Record the OK for the plan as it is now. Only a person's action calls this."""
    if not by.strip():
        raise RunError("say who OKs the plan")
    if run.state()["state"] != "planned":
        raise RunError("only a plan in state 'planned' can be OK'd")
    if any_registered():
        raise RunError("an approval key is registered: OK plans with `c5t-harness plan sign`")
    digest = sha256_file(run.path / "plan.md")
    record = {
        "plan_sha256": digest,
        "by": by,
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "diagrams": diagrams.for_ok(run),
    }
    (run.path / OK_FILE).write_bytes(canonical(record) + b"\n")
    run.move("plan_ok", by=by, plan_sha256=digest)
    return record


def check(run: RunFolder, kind: str) -> tuple[bool, str]:
    """May this turn start? (True, "") or (False, why). Only a code turn needs the OK."""
    if kind not in KINDS:
        return False, f"turn kind must be one of {KINDS}"
    if kind != "code":
        return True, ""
    return _has_ok(run)


def _has_ok(run: RunFolder) -> tuple[bool, str]:
    try:
        state = run.state()["state"]
        record = json.loads((run.path / OK_FILE).read_text("utf-8"))
    except (OSError, ValueError, RunError):
        return False, "PLAN_NOT_OK: no OK'd plan in this run folder"
    if state not in ("plan_ok", "running"):
        return False, f"PLAN_NOT_OK: run is {state}"
    if isinstance(record, dict) and any_registered():
        return approval_batch.check(run, record, AnyRegistered(keys_file()))
    if not isinstance(record, dict) or record.get("plan_sha256") != sha256_file(
        run.path / "plan.md"
    ):
        return False, "PLAN_NOT_OK: plan.md changed after the OK"
    return True, ""
