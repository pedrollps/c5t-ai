"""Fingerprints a run's output for the repeat check, ignoring fields that change every run."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

VOLATILE_KEYS = frozenset(
    {"timestamp", "started_at", "finished_at", "duration_s", "run_id", "elapsed_s", "pid"}
)


def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def payload_hash(payload: dict[str, Any] | None) -> str:
    """sha256 of the verdict payload with volatile keys dropped and keys sorted."""
    text = json.dumps(_strip(payload or {}), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def file_hash(path: str) -> str:
    """sha256 of an artifact such as the Anexo A .tex; empty when there is none."""
    if not path or not Path(path).is_file():
        return ""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
