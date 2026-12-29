"""Tests for the chained call log: chain, tamper checks, schema, many writers."""

from __future__ import annotations

import json
import multiprocessing
from pathlib import Path
from typing import Any

import pytest

from c5t.core import call_log, call_record, call_schema
from c5t.core.call_log import GENESIS, CallLog


def test_chain_holds_and_survives_reopen(tmp_path: Path, record: dict[str, Any]) -> None:
    path = tmp_path / "run" / "calls.jsonl"
    first = CallLog(path).append(record)
    assert first["prev_sha256"] == GENESIS
    CallLog(path).append(record)
    CallLog(path).append(record)
    assert call_schema.check_file(path) == []
    lines = call_log.read(path)
    assert len({line["id"] for line in lines}) == 3
    assert call_log.last_hash(path) != GENESIS


def test_log_sets_chain_fields_itself(tmp_path: Path, record: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="sets these fields"):
        CallLog(tmp_path / "c.jsonl").append({**record, "id": "x"})


def test_edit_remove_and_reorder_break_the_chain(tmp_path: Path, record: dict[str, Any]) -> None:
    path = tmp_path / "c.jsonl"
    log = CallLog(path)
    for _ in range(3):
        log.append(record)
    lines = path.read_text("utf-8").splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n", newline="\n")
    assert call_log.verify(path) == [
        "line 2: prev_sha256 does not match the line before (edited, removed or reordered)"
    ]
    edited = [lines[0], lines[1].replace('"status":"OK"', '"status":"FAILED"'), lines[2]]
    path.write_text("\n".join(edited) + "\n", newline="\n")
    assert any(p.startswith("line 3") for p in call_log.verify(path))


def test_hand_spacing_and_garbage_are_reported(tmp_path: Path, record: dict[str, Any]) -> None:
    path = tmp_path / "c.jsonl"
    line = CallLog(path).append(record)
    path.write_text(json.dumps(line) + "\nnot json\n")
    problems = call_log.verify(path)
    assert "canonical" in problems[0] and problems[1] == "line 2: not JSON"


def test_schema_catches_a_bad_record(tmp_path: Path, record: dict[str, Any]) -> None:
    path = tmp_path / "c.jsonl"
    bad = {**record, "usage": {**record["usage"], "output_tokens": -1}}
    CallLog(path).append(bad)
    problems = call_schema.check_file(path)
    assert problems and "usage/output_tokens" in problems[0]


def test_last_hash_reads_long_logs_from_the_end(tmp_path: Path, record: dict[str, Any]) -> None:
    path = tmp_path / "c.jsonl"
    log = CallLog(path)
    big = {**record, "detail": {"pad": "x" * 9000}}
    for _ in range(3):
        log.append(big)
    newest = path.read_bytes().splitlines(keepends=True)[-1]
    from c5t.core.hashing import sha256_bytes

    assert call_log.last_hash(path) == sha256_bytes(newest)
    assert call_log.last_hash(tmp_path / "none.jsonl") == GENESIS


def _write_many(path: str, count: int) -> None:
    rec = call_record.build(
        source="proxy", kind="proxy", agent="router", status="OK", request_sha256="c" * 64
    )
    log = CallLog(Path(path))
    for _ in range(count):
        log.append(rec)


def test_two_processes_keep_one_chain(tmp_path: Path) -> None:
    path = tmp_path / "shared.jsonl"
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_write_many, args=(str(path), 15)) for _ in range(2)]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(60)
    assert len(call_log.read(path)) == 30
    assert call_log.verify(path) == []
