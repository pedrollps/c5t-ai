"""Plan diagrams before the plan OK: herdr-architect checks the plan's views and draws them.

When plan.md has a "## Views" section (herdr-architect's format: D2 diagrams of what changes,
how it flows, what data...), `architect check --json` runs first; a plan with errors can't be
OK'd until they're fixed, because the owner should review a plan whose diagrams compile and whose
steps point at real boxes. Then `architect render` draws each view, and diagrams.json records
the plan's hash, the check's result and every SVG's hash, so the OK names the exact pictures
it was given. herdr-architect (MIT) needs Node 20, d2 and rsvg-convert, and its authors don't
support Windows: where `architect` isn't installed the OK goes ahead and says the diagrams
were not drawn. A plan with no views needs no diagrams.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical, sha256_file
from c5t.core.run_folder import RunError, RunFolder

FILE = "diagrams.json"
TIMEOUT_S = 120


def has_views(plan: Path) -> bool:
    return any(line.strip().lower() == "## views" for line in plan.read_text("utf-8").splitlines())


def architect() -> list[str] | None:
    """How to run herdr-architect here: C5T_ARCHITECT (a .mjs path or a command), else PATH."""
    given = os.environ.get("C5T_ARCHITECT", "")
    if given.endswith(".mjs"):
        node = shutil.which("node")
        return [node, given] if node and Path(given).is_file() else None
    found = shutil.which(given or "architect")
    return [found] if found else None


def prepare(run: RunFolder) -> dict[str, Any]:
    """Check and draw the plan's views; write diagrams.json and return what it holds."""
    plan = run.path / "plan.md"
    record: dict[str, Any] = {"plan_sha256": str(sha256_file(plan))}
    tool = architect()
    if not has_views(plan):
        record["status"] = "no views in the plan"
    elif tool is None:
        record["status"] = "not drawn: herdr-architect is not installed here"
    else:
        record |= _check_and_draw(tool, plan, run.path / "diagrams")
    (run.path / FILE).write_bytes(canonical(record) + b"\n")
    return record


def _check_and_draw(tool: list[str], plan: Path, out: Path) -> dict[str, Any]:
    checked = _run([*tool, "check", "--json", str(plan)])
    issues = json.loads(checked.stdout or "{}").get("issues", [])
    errors = [i for i in issues if i.get("severity") == "error"]
    if errors:
        return {"status": "check failed", "errors": errors}
    drawn = _run([*tool, "render", "--out", str(out), str(plan)])
    if drawn.returncode != 0:
        return {"status": "check failed", "errors": [{"message": drawn.stderr.strip()[:300]}]}
    svgs = {p.name: str(sha256_file(p)) for p in sorted(out.glob("*.svg"))}
    warnings = [i.get("message", "") for i in issues if i.get("severity") != "error"]
    return {"status": "drawn", "svg_sha256": svgs, "warnings": warnings}


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (herdr-architect, found as above)
        argv, capture_output=True, text=True, timeout=TIMEOUT_S, check=False
    )


def for_ok(run: RunFolder) -> dict[str, Any]:
    """What the OK records about the diagrams; refuses if they are missing or out of date."""
    plan = run.path / "plan.md"
    try:
        record = json.loads((run.path / FILE).read_text("utf-8"))
    except (OSError, ValueError):
        record = prepare(run)
    if record.get("plan_sha256") != str(sha256_file(plan)):
        record = prepare(run)  # the plan changed since they were drawn
    if record["status"] == "check failed":
        raise RunError(
            "architect check found errors in the plan's views: "
            + "; ".join(i.get("message", "") for i in record["errors"][:3])
        )
    return {"status": record["status"], "diagrams_sha256": str(sha256_file(run.path / FILE))}
