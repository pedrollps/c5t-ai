"""Creates and keeps one run folder, .c5t/runs/<id>/, with its state file and JSON-lines run log.

Layout: run.json (id, intent, state, history), plan.md, criteria.toml (a copy of the criteria
the run is judged by, with its hash), review.md, receipt.json (the judge writes it), evidence/,
calls.jsonl (c5t.call.v1 lines) and run.log (one JSON line per event). Writes hold a file lock,
so the gateway, a bridge and the judge can work in one folder at once.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .hashing import canonical, sha256_file
from .lock import FileLock

RUNS = Path(".c5t") / "runs"
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
STATES = ("created", "planned", "plan_ok", "running", "done", "failed")
NEXT = {
    "created": ("planned", "failed"),
    "planned": ("planned", "plan_ok", "failed"),
    "plan_ok": ("planned", "running", "failed"),
    "running": ("done", "failed"),
    "done": (),
    "failed": (),
}
FILES = ("plan.md", "review.md")


class RunError(ValueError):
    """A run folder that is missing, malformed, or asked for a move its state doesn't allow."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def new_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)


class RunFolder:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.id = path.name
        if not ID_RE.fullmatch(self.id):
            raise RunError(f"not a run id: {self.id!r}")

    @classmethod
    def create(
        cls, root: Path, intent_id: str | None = None, criteria: Path | None = None
    ) -> RunFolder:
        folder = cls(root / new_id())
        folder.path.mkdir(parents=True)
        (folder.path / "evidence").mkdir()
        for name in FILES:
            (folder.path / name).write_text("", encoding="utf-8", newline="\n")
        crit = folder._copy_criteria(criteria)
        state = {"id": folder.id, "intent_id": intent_id, "state": "created", "criteria": crit}
        state["history"] = [{"state": "created", "ts": _now()}]
        folder._write_state(state)
        folder.log("run_created", intent_id=intent_id)
        return folder

    @classmethod
    def open(cls, root: Path, run_id: str) -> RunFolder:
        if not ID_RE.fullmatch(run_id):
            raise RunError(f"not a run id: {run_id!r}")
        folder = cls(root / run_id)
        if _is_link(folder.path) or folder.state_file.is_symlink():
            raise RunError("linked run folder or state file")
        if not folder.state_file.is_file():
            raise RunError(f"no run folder {run_id} under {root}")
        return folder

    @property
    def state_file(self) -> Path:
        return self.path / "run.json"

    @property
    def calls(self) -> Path:
        return self.path / "calls.jsonl"

    def _copy_criteria(self, criteria: Path | None) -> dict[str, Any] | None:
        if criteria is None:
            return None
        data = criteria.read_bytes()
        (self.path / "criteria.toml").write_bytes(data)
        return {"source": str(criteria), "sha256": sha256_file(self.path / "criteria.toml")}

    def state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.state_file.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            raise RunError(f"run.json unreadable: {exc}") from exc
        if not isinstance(data, dict) or data.get("state") not in STATES:
            raise RunError("run.json has no known state")
        if data.get("id") != self.id or not isinstance(data.get("history"), list):
            raise RunError("run.json has inconsistent identity or history")
        return data

    def _write_state(self, data: dict[str, Any]) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_bytes(canonical(data) + b"\n")
        os.replace(tmp, self.state_file)

    def move(self, to: str, **note: Any) -> dict[str, Any]:
        """Change state under the lock; refuses moves the state machine doesn't allow."""
        if note.keys() & {"ts", "state", "run", "event"}:
            raise RunError("reserved transition field")
        with FileLock(self.state_file):
            data = self.state()
            if to not in NEXT[data["state"]]:
                raise RunError(f"run {self.id} can't go from {data['state']} to {to}")
            data["state"] = to
            data["history"].append({"state": to, "ts": _now(), **note})
            self._write_state(data)
        self.log("state", to=to, **note)
        return data

    def log(self, event: str, **fields: Any) -> None:
        """One JSON line in run.log (stdlib, in place of structlog)."""
        if fields.keys() & {"ts", "run"}:
            raise RunError("reserved log field")
        line = {"ts": _now(), "run": self.id, "event": event, **fields}
        path = self.path / "run.log"
        with FileLock(path), path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")

    def events(self) -> list[dict[str, Any]]:
        path = self.path / "run.log"
        if not path.is_file():
            return []
        out = []
        for raw in path.read_text("utf-8").splitlines():
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue
        return out


def runs_root(worktree: Path, override: str | None = None) -> Path:
    """Where run folders live: C5T_RUNS_DIR, an explicit path, or <worktree>/.c5t/runs."""
    chosen = override or os.environ.get("C5T_RUNS_DIR")
    return Path(chosen) if chosen else worktree / RUNS


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def all_runs(root: Path) -> list[RunFolder]:
    if not root.is_dir():
        return []
    found = [
        p for p in root.iterdir() if ID_RE.fullmatch(p.name) and not _is_link(p) and p.is_dir()
    ]
    ready = [p for p in found if not (p / "run.json").is_symlink() and (p / "run.json").is_file()]
    return [RunFolder(p) for p in sorted(ready, key=lambda p: (_created(p), p.name))]


def _created(folder: Path) -> str:
    """When a run was created (its first history entry); ids made in the same second have
    random suffixes, so the name alone does not order them."""
    try:
        state = json.loads((folder / "run.json").read_text("utf-8"))
        return str(state["history"][0]["ts"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return ""
