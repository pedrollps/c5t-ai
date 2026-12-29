"""Paging in the plan stage: the question, says and notes page memory into a context file."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from c5t.decisions.meeting import stage_pager
from c5t.decisions.meeting.cli import main

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec(stage_pager.PAGING) is None, reason="tool_missing: c5t paging"
)


def _cli(capsys, root: str, *words: str) -> dict:
    assert main(["--root", root, "stage", *words]) == 0
    return json.loads(capsys.readouterr().out)


def test_each_turn_carries_on_the_same_pager(tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "memory.toml"
    cfg.write_text('[memory]\ndb = "db/m.db"\nreceipts = "db/r.jsonl"\n', "utf-8")
    root = str(tmp_path / "dec")
    opened = _cli(
        capsys,
        root,
        "open",
        "P1",
        "--question",
        "belt slip at high ratio?",
        "--by",
        "owner",
        "--memory-config",
        str(cfg),
    )
    assert opened["pager"]["l1"].startswith("pager/l1-")
    _cli(capsys, root, "note", "P1", "--by", "qwen", "--text", "belt slip needs clamp margin")
    said = _cli(capsys, root, "say", "P1", "--by", "owner", "--text", "clamp margin on belt slip")
    stage = tmp_path / "dec" / "stages" / "P1" / "pager"
    log = [json.loads(x) for x in (stage / "log.jsonl").read_text("utf-8").splitlines()]
    assert [e["turn"] for e in log] == [1, 2, 3]  # one session across three commands
    assert (stage / said["pager"]["l1"].split("/")[-1]).is_file()
    assert any(p.startswith("p0") for p in said["pager"]["pages"])  # the note came back as a page


def test_no_memory_no_paging(tmp_path: Path, capsys) -> None:
    opened = _cli(capsys, str(tmp_path), "open", "P2", "--question", "q", "--by", "owner")
    assert "pager" not in opened
