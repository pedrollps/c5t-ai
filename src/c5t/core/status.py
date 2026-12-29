"""Short project state as JSON (`c5t-core status --json`), small enough for the router's window.

Git branch, HEAD and how many files changed; how many runs exist and are open; the newest run's
state; and the newest run's calls (last status, failures, tokens per agent). Missing parts are
null, never guessed. The router reads this; it decides nothing by itself.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import call_log, git, tokens
from .run_folder import RunError, RunFolder, all_runs, runs_root

SCHEMA = "c5t.status.v1"
OPEN = ("created", "planned", "plan_ok", "running")
RECENT = 10


def git_state(worktree: Path) -> dict[str, Any] | None:
    head = git.run(worktree, "rev-parse", "HEAD")
    if head is None:
        return None
    branch = git.run(worktree, "rev-parse", "--abbrev-ref", "HEAD") or ""
    porcelain = git.run(worktree, "status", "--porcelain") or ""
    return {
        "branch": branch.strip() or None,
        "head": head.strip(),
        "changed_files": len([ln for ln in porcelain.splitlines() if ln.strip()]),
    }


def _run_state(run: RunFolder) -> dict[str, Any] | None:
    try:
        data = run.state()
    except RunError:
        return {"id": run.id, "state": "unreadable"}
    return {
        "id": run.id,
        "state": data["state"],
        "intent_id": data.get("intent_id"),
        "since": data["history"][-1]["ts"] if data.get("history") else None,
    }


def _calls(run: RunFolder) -> dict[str, Any] | None:
    if not run.calls.is_file():
        return None
    lines = call_log.read(run.calls)
    recent = lines[-RECENT:]
    per_agent = tokens.totals(lines, "agent")
    return {
        "count": len(lines),
        "last_status": lines[-1].get("status") if lines else None,
        "failed_recent": sum(1 for ln in recent if ln.get("status") != "OK"),
        "tokens_by_agent": {
            name: row["input_tokens"] + row["output_tokens"] for name, row in per_agent.items()
        },
        "chain_ok": not call_log.verify(run.calls),
    }


def status(worktree: Path, runs_dir: str | None = None) -> dict[str, Any]:
    runs = all_runs(runs_root(worktree, runs_dir))
    states = [_run_state(r) for r in runs]
    latest = runs[-1] if runs else None
    return {
        "schema": SCHEMA,
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git_state(worktree),
        "runs": {
            "total": len(runs),
            "open": sum(1 for s in states if s and s["state"] in OPEN),
            "latest": states[-1] if states else None,
        },
        "latest_calls": _calls(latest) if latest else None,
    }
