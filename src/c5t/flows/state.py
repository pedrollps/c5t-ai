"""Keeps a run's state (state.json in the run folder) so a flow can stop and resume the next day."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from c5t.core.replace import replace
from c5t.flows.flowfile import Flow, folder_sha256


class StateError(RuntimeError):
    """A run folder that can't be resumed safely."""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def new(run: Path, flow: Flow, root: Path, params: dict, paths: dict) -> dict:
    if (run / "state.json").exists():
        raise StateError(f"{run} already holds a run; resume it or pick another folder")
    run.mkdir(parents=True, exist_ok=True)
    state = {
        "flow": flow.name,
        "flow_folder": str(flow.folder),
        "flow_sha256": folder_sha256(flow.folder),
        "root": str(root.resolve()),
        "params": params,
        "paths": paths,
        "started": now(),
        "steps": {},
        "answers": {},
    }
    save(run, state)
    return state


def load(run: Path) -> dict:
    try:
        return json.loads((run / "state.json").read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise StateError(f"no readable state.json in {run}: {exc}") from exc


def save(run: Path, state: dict) -> None:
    tmp = run / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True), "utf-8", newline="\n")
    replace(tmp, run / "state.json")


def check(run: Path, state: dict, flow: Flow) -> None:
    """Refuse to resume when the flow or a saved step output changed since it was written."""
    if folder_sha256(flow.folder) != state["flow_sha256"]:
        raise StateError(f"flow {flow.name} changed since this run started; start a new run")
    for step_id, rec in state["steps"].items():
        out = rec.get("out")
        if out and sha256_file(run / out) != rec.get("out_sha256"):
            raise StateError(f"the saved output of step {step_id} was changed after it ran")
