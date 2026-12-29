"""Exercise baseline completion, failure accounting and immutable output on synthetic receipts."""

from __future__ import annotations

import json
import zipfile

import pytest

from c5t.core.hashing import sha256_bytes
from c5t.verification.checkrun.baseline import EXPECTED, TASKS, read_archive
from c5t.verification.checkrun.baseline_freeze import main


@pytest.fixture
def records(tmp_path):
    rows = []
    for name, task in EXPECTED.items():
        unit, metrics = TASKS[task]
        folder = tmp_path / "deliveries" / name
        folder.mkdir(parents=True)
        scores = {key: {"rmse": int(name[-1])} for key in metrics}
        raw = {"task": task, "unit": unit, "tests": scores}
        (folder / "grade.json").write_text(json.dumps(raw), encoding="utf-8")
        rows.append(json.dumps({"run": name, "tokens": 10, "minutes": 2.5, "tool_uses": 1}))
    (tmp_path / "ledger.jsonl").write_text("\n".join(rows), encoding="utf-8")
    (tmp_path / "tools").mkdir()
    for file in ("common.md", "grade.py", "simrun.py", "setup.py"):
        (tmp_path / "tools" / file).write_text("# synthetic tool fixture\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("missing", ["ledger", "grade"])
def test_missing_evidence_never_freezes(records, missing):
    target = records / "evidence.zip"
    if missing == "ledger":
        path = records / "ledger.jsonl"
        path.write_bytes(path.read_bytes().split(b"\n", 1)[1])
    else:
        (records / "deliveries/emps-c5t-r3/grade.json").unlink()
    assert main([str(records), "--freeze", str(target)]) == 3
    assert not target.exists()


def test_duplicate_run_is_rejected(records):
    path = records / "ledger.jsonl"
    path.write_bytes(path.read_bytes() + b"\n" + path.read_bytes().splitlines()[0])
    with pytest.raises(ValueError, match="duplicate"):
        read_archive(records)


@pytest.mark.parametrize("bad", [-1, True, "0", float("nan"), float("inf")])
def test_invalid_scores_are_rejected(records, bad):
    path = records / "deliveries/emps-plain-r2/grade.json"
    data = json.loads(path.read_bytes())
    data["tests"]["test"]["rmse"] = bad
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        read_archive(records)


def test_failures_count_and_evidence_cannot_be_overwritten(records):
    path = records / "deliveries/emps-plain-r2/grade.json"
    data = json.loads(path.read_bytes())
    data["tests"]["test"] = {"error": "solver failed"}
    path.write_text(json.dumps(data), encoding="utf-8")
    target = records / "evidence.zip"
    args = [str(records), "--freeze", str(target)]
    assert main(args) == 0
    with zipfile.ZipFile(target) as bundle:
        hashes = json.loads(bundle.read("SHA256.json"))
        assert all(sha256_bytes(bundle.read(key)) == digest for key, digest in hashes.items())
        assert b"plain | 3 | 1 | 1.000000 | 2.000000 | 2.000000 | 3.000000" in bundle.read(
            "RESULTS.md"
        )
    before = target.read_bytes()
    with pytest.raises(SystemExit):
        main(args)
    assert target.read_bytes() == before
