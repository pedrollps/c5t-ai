"""Shared helpers: a tiny flow in a temp folder, and the staging source folders on PYTHONPATH."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

STAGING = Path(__file__).resolve().parents[4]


def py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def say(status: str, reason: str = "") -> list[str]:
    return py(f"print({json.dumps(json.dumps({'status': status, 'reason': reason}))})")


def write_flow(folder: Path, steps: list[dict], **extra: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    lines = ['name = "tiny"', 'about = "test flow"']
    for table, values in extra.items():
        lines += [f"[{table}]", *(f"{k} = {json.dumps(v)}" for k, v in values.items())]
    for s in steps:
        lines.append("[[step]]")
        lines += [f"{k} = {json.dumps(v)}" for k, v in s.items()]
    (folder / "flow.toml").write_text("\n".join(lines) + "\n", "utf-8")
    return folder


@pytest.fixture
def staging_path(monkeypatch: pytest.MonkeyPatch) -> Path:
    srcs = [str(STAGING / "src")]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(srcs))
    return STAGING
