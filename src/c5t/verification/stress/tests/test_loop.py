"""The loop stress runs end to end on the staged repo and every case behaves."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.stress import loop

ROOT = Path(__file__).resolve().parents[5]


def test_bad_diffs_are_all_different() -> None:
    diffs = loop.bad_diffs(ROOT)
    assert len(diffs) >= 12 and len(set(diffs.values())) == len(diffs)


def test_report_fails_on_any_misbehaving_case() -> None:
    good = loop.Outcome("a", "PASS", "PASS", True)
    bad = loop.Outcome("b", "not PASS", "PASS", False)
    assert loop.report([good])[0] == "PASS"
    verdict, text = loop.report([good, bad])
    assert verdict == "FAIL" and "| b | not PASS | PASS | NO |" in text


@pytest.mark.parametrize("part", loop.PARTS)
def test_whole_loop_on_the_staged_repo(part: str, tmp_path: Path, capsys) -> None:
    """The whole loop, one part per test so the suite can run the parts side by side."""
    argv = ["--root", str(ROOT), "--work", str(tmp_path / "w"), "--workers", "2", "--part", part]
    code = loop.main(argv)
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (code, last["status"]) == (0, "PASS")


def test_the_parts_cover_every_job() -> None:
    every = loop._jobs(ROOT)
    split = [job for part in loop.PARTS for job in loop._jobs(ROOT, part)]
    assert sorted(j[0] for j in split) == sorted(j[0] for j in every)
