"""Tests for the hardware step: Renode missing or not wired; the board never flashes."""

import os
import stat

from c5t.verification.packs.firmware.checks import CHECKS
from c5t.verification.packs.firmware.result import Status


def test_renode_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    res = CHECKS["firmware.renode"]({"optional": True})
    assert res.status is Status.SKIPPED and res.reason.startswith("tool_missing")
    res = CHECKS["firmware.renode"]({})
    assert res.status is Status.FAIL and res.reason.startswith("tool_missing")


def test_renode_present_but_not_wired(monkeypatch, tmp_path):
    fake = tmp_path / ("renode.exe" if os.name == "nt" else "renode")
    fake.write_text("#!/bin/sh\nexit 0\n", "utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(tmp_path))
    res = CHECKS["firmware.renode"]({"elf": "fw.elf"})
    assert res.status is Status.INDETERMINATE
    assert "not written yet" in res.reason


def test_renode_bad_input():
    assert CHECKS["firmware.renode"]([]).status is Status.FAIL


def test_board_never_flashes():
    res = CHECKS["firmware.board"]({"optional": True})
    assert res.status is Status.INDETERMINATE
    assert res.evidence["flashed"] is False
    assert "The owner's OK" in res.reason
