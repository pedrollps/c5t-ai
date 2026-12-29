"""Tests for the file lock: one holder at a time, timeout, stale lock removal."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from c5t.core.lock import FileLock, LockTimeout


def test_second_holder_waits_then_times_out(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    with FileLock(target):
        assert (tmp_path / "state.json.lock").exists()
        with pytest.raises(LockTimeout, match="pid"):
            FileLock(target, timeout_s=0.2).acquire()
    assert not (tmp_path / "state.json.lock").exists()
    with FileLock(target, timeout_s=0.2):
        pass


def test_stale_lock_is_removed(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    stale = tmp_path / "state.json.lock"
    stale.write_text("{}")
    old = time.time() - 1000
    os.utime(stale, (old, old))
    with FileLock(target, timeout_s=1, stale_s=10):
        assert stale.exists()


def test_release_without_acquire_leaves_others_alone(tmp_path: Path) -> None:
    target = tmp_path / "s"
    holder = FileLock(target)
    holder.acquire()
    FileLock(target).release()
    assert holder.path.exists()
    holder.release()


def test_live_lock_and_replaced_lock(tmp_path):
    owner = FileLock(tmp_path / "job")
    owner.acquire()
    os.utime(owner.path, (1, 1))
    with pytest.raises(LockTimeout):
        FileLock(tmp_path / "job", timeout_s=0.01, stale_s=1).acquire()
    owner.path.unlink()
    with FileLock(tmp_path / "job"):
        owner.release()
        assert owner.path.exists()
