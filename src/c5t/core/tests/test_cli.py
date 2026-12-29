"""Tests for the c5t-core command line."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from c5t.core.call_log import CallLog
from c5t.core.cli import main


def test_verify_and_last_hash(
    tmp_path: Path, record: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "calls.jsonl"
    CallLog(path).append(record)
    assert main(["calls", "verify", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert main(["calls", "last-hash", str(path)]) == 0
    assert len(json.loads(capsys.readouterr().out)["last_hash"]) == 64
    path.write_text("junk\n")
    assert main(["calls", "verify", str(path)]) == 1
    assert main(["calls", "verify", str(tmp_path / "missing")]) == 1
