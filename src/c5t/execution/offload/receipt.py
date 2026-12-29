"""Checks what came back against the plan and the run's own manifest, and writes the receipt."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path


def _sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _inputs_match(plan: dict, seen: dict) -> bool:
    """Kaggle mounts the dataset under its own folder name, so compare by the path inside it."""
    inside = {
        k.split("/", 1)[1] if "/" in k else k: v
        for k, v in seen.items()
        if not k.endswith("-metadata.json")
    }
    return all(inside.get(name) == sha for name, sha in plan["inputs"].items())


def _problems(plan: dict, m: dict, out: Path, state: str) -> list[str]:
    bad = [n for n, sha in m["outputs"].items() if not (out / n).is_file() or _sha(out / n) != sha]
    checks = [
        (not bad, f"{len(bad)} outputs differ from the run's manifest: {bad[:5]}"),
        (_inputs_match(plan, m["inputs"]), "the inputs Kaggle saw differ from the plan"),
        (m["script_sha256"] == next(iter(plan["script"].values())), "the script differs"),
        (not m["error"], f"the script failed: {(m['error'] or ' ').strip().splitlines()[-1:]}"),
        (state == "COMPLETE", f"Kaggle reports {state}"),
    ]
    return [why for ok, why in checks if not ok]


def verify(plan: dict, out: Path, state: str) -> dict:
    manifest_path = out / "c5t-manifest.json"
    if not manifest_path.is_file():
        return {
            "status": "ERROR",
            "reason": f"run ended {state} with no manifest",
            "kaggle_status": state,
        }
    m = json.loads(manifest_path.read_text("utf-8"))
    problems = _problems(plan, m, out, state)
    return {
        "status": "ERROR" if problems else "OK",
        "reason": "; ".join(problems) or "outputs match the run's manifest",
        "kaggle_status": state,
        "plan_id": plan["plan_id"],
        "kernel": plan["kernel"],
        "outputs": m["outputs"],
        "manifest_sha256": _sha(manifest_path),
        "gpu": m["gpu"],
        "seconds": m["seconds"],
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def write(receipt: dict, out: Path) -> Path:
    path = out.parent / "receipt.json"
    path.write_text(json.dumps(receipt, indent=1, sort_keys=True), "utf-8", newline="\n")
    return path
