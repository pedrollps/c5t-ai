"""Send-back loop: the check fails a draft with reasons, the worker rewrites; after 3, the owner."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from c5t.verification.packs.writing.human.check import check
from c5t.verification.packs.writing.human.profile import Profile
from c5t.verification.packs.writing.result import BadInputError


def _fill(argv: list[str], draft: Path, reasons: Path, attempt: int) -> list[str]:
    table = {"{draft}": str(draft), "{reasons}": str(reasons), "{attempt}": str(attempt)}
    return [table.get(a, a) for a in argv]


def revise(
    worker: list[str], draft: Path, p: Profile, folder: Path, tries: int = 3, timeout: float = 1800
) -> dict:
    """Runs `worker` (rewrites {draft} from {reasons}) until the check passes or tries end."""
    if "{draft}" not in worker:
        raise BadInputError("the worker command needs a {draft} argument")
    folder.mkdir(parents=True, exist_ok=True)
    log = []
    for attempt in range(1, tries + 1):
        reasons = folder / f"reasons-{attempt}.json"
        res = check(draft.read_text("utf-8"), p)
        reasons.write_text(json.dumps(res.to_dict(), indent=1), "utf-8", newline="\n")
        log.append(
            {
                "attempt": attempt,
                "status": res.status.value,
                "problems": len(res.evidence["problems"]),
            }
        )
        if res.status.value != "FAIL":
            return {"state": "checked", "result": res.to_dict(), "tries": log}
        done = subprocess.run(  # noqa: S603 - The owner's configured worker command, no shell
            _fill(worker, draft, reasons, attempt),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        if done.returncode != 0:
            return {"state": "worker failed", "exit": done.returncode, "tries": log}
    last = check(draft.read_text("utf-8"), p)
    log.append(
        {
            "attempt": tries + 1,
            "status": last.status.value,
            "problems": len(last.evidence["problems"]),
        }
    )
    state = (
        "checked"
        if last.status.value != "FAIL"
        else f"still failing after {tries} rewrites: the owner's turn"
    )
    return {"state": state, "result": last.to_dict(), "tries": log}
