"""Finds Codex's own session file for a thread and reads the model it actually used.

Codex keeps a rollout file per session under $CODEX_HOME/sessions/YYYY/MM/DD/, named with the
thread id. Its turn context names the model. This is best effort: the layout is from the
Codex source, not the docs, so the PC session checks it on the installed version.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def codex_home() -> Path:
    env = os.environ.get("CODEX_HOME")
    return Path(env) if env else Path.home() / ".codex"


def find_rollout(thread_id: str | None, home: Path | None = None) -> Path | None:
    if not thread_id or any(c in thread_id for c in "/\\*?[]"):
        return None
    sessions = (home or codex_home()) / "sessions"
    if not sessions.is_dir():
        return None
    hits = sorted(sessions.rglob(f"rollout-*{thread_id}*.jsonl"))
    return hits[-1] if hits else None


def model_in_rollout(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    found = None
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        payload = obj.get("payload") if isinstance(obj, dict) else None
        if isinstance(payload, dict) and isinstance(payload.get("model"), str):
            found = payload["model"]
    return found
