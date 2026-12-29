"""Check the ablation count, serial supervisor, offline grading and duplicate protection."""

import os
import sys
from collections import Counter

import pytest

from c5t.verification.checkrun.campaign import run_development, schedule, summarize
from c5t.verification.checkrun.worker import Worker


def test_schedule():
    assert Counter(a for _, a, _ in schedule()) == dict(A=9, B=3, C=3, D=3, E=3, F=9)
    assert Counter(a for _, a, _ in schedule(blind=True)) == dict(A=6, F=6)


@pytest.mark.skipif(os.name != "posix", reason="POSIX worker")
def test_offline(tmp_path):
    cmd = [
        sys.executable,
        "-c",
        "import json; print(json.dumps(dict(validation_rmse=1,model='m',report='r')))",
    ]
    worker = Worker(cmd, tmp_path)
    calls = []

    def grade(task, folder):
        assert worker.proc.returncode is not None
        calls.append(task)
        return {"tests": {"test": {"rmse": 0.42}}}

    args = (tmp_path, ("emps", "A", 1), worker, grade, ["test"], "mm")
    rows = run_development(*args)
    assert calls == ["emps"]
    assert len(rows) == 5
    assert all(r["mean"] == 0.42 for r in summarize(rows))
    with pytest.raises(FileExistsError):
        run_development(*args)
    with pytest.raises(ValueError):
        summarize(rows + rows)


@pytest.mark.skipif(os.name != "posix", reason="POSIX worker")
def test_timeout(tmp_path):
    from time import monotonic

    worker = Worker([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path)
    worker.start(monotonic() + 0.1)
    try:
        assert worker.receive(100) is None
    finally:
        worker.stop()
    assert worker.proc.returncode != 0


def test_stale_and_changed_snapshots(tmp_path):
    from c5t.verification.checkrun.budget import Timeline
    from c5t.verification.checkrun.campaign import offline

    line = Timeline(0)
    line.submit(1, 1, b"model", b"report")
    line.finish(tmp_path)
    args = (tmp_path, ("emps", "A", 1), 1, None, ["test"], "mm")
    (tmp_path / "15/model.mo").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        list(offline(*args))
    Timeline(0).finish(tmp_path)
    assert all(r["rmse"] is None for r in offline(*args))
