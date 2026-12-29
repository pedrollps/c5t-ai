"""Persist improved submissions atomically and reconstruct cutoffs without running an agent."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def atomic(path: Path, data: bytes):
    with NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        pending.write(data)
        pending.flush()
        os.fsync(pending.fileno())
    os.replace(pending.name, path)
    if os.name == "posix":
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def commit(root, entry):
    score, elapsed, model, report = entry
    data = json.dumps(
        dict(score=score, elapsed=elapsed, model=model.decode(), report=report.decode()),
        allow_nan=False,
    ).encode()
    folder = root / "accepted"
    folder.mkdir(exist_ok=True)
    atomic(folder / (hashlib.sha256(data).hexdigest() + ".json"), data)


def recover(root):
    from c5t.verification.checkrun.budget import Timeline

    records = []
    for path in (root / "accepted").glob("*.json"):
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != path.stem:
            raise ValueError("corrupt submission")
        records.append(json.loads(data))
    line = Timeline(0)
    for row in sorted(records, key=lambda r: r["elapsed"]):
        line.submit(row["elapsed"], row["score"], row["model"].encode(), row["report"].encode())
    return line.finish(root)
