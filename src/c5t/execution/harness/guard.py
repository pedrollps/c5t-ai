"""The gateway's preflight: a worker turn runs only with an OK'd plan and no brake from memory.

The gateway already runs ``worker.preflight`` before every worker turn and refuses the turn
when it fails. Pointing it at ``c5t-harness guard RUN --memory-config M --intent I`` makes the
gateway respect the two stops of the plan: the run folder must hold an OK'd plan that hasn't
changed (``plan_gate``), and memory's three-try brake for the intent must be off (asked through
memory's own command, ``c5t-session history``, never an import).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from c5t.core.run_folder import RunError, RunFolder

from . import plan_gate

SESSION = "c5t.memory.store.session_cli"


def brake(memory_config: str, intent: str) -> str:
    """'' when memory lets the intent try again, else why not."""
    done = subprocess.run(  # noqa: S603 (fixed module, argv, no shell)
        [sys.executable, "-m", SESSION, "--config", memory_config, "history", "--intent", intent],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    if done.returncode not in (0, 1):
        return f"memory could not answer (exit {done.returncode})"
    try:
        on = bool(json.loads(done.stdout)["brake_on"])
    except (ValueError, KeyError, TypeError):
        return "memory gave no answer about the brake"
    return f"BRAKE: three failed tries at {intent}; the owner resets it" if on else ""


def check(run_folder: Path, memory_config: str = "", intent: str = "") -> tuple[bool, str]:
    try:
        run = RunFolder.open(run_folder.parent, run_folder.name)
    except (RunError, OSError) as exc:
        return False, f"PLAN_NOT_OK: {exc}"
    ok, why = plan_gate.check(run, "code")
    if not ok:
        return False, why
    if memory_config and intent:
        stop = brake(memory_config, intent)
        if stop:
            return False, stop
    return True, ""
