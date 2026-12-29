"""Unsafe jobs are refused, the plan is confirmed, a run comes back checked against its manifest."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from c5t.execution.offload import bundle, kaggle, receipt
from c5t.execution.offload.cli import main
from c5t.execution.offload.job import JobError, load

HERE = Path(__file__).parent
FIX = HERE / "fixtures" / "sum_job"


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "job"
    shutil.copytree(FIX, dest)
    return dest


@pytest.fixture
def standin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from c5t.core.tests.fixture_tools import python_tool

    body = (HERE / "fake" / "kaggle_standin.py").read_text("utf-8")
    exe = python_tool(tmp_path / "kaggle", body)
    monkeypatch.setenv("C5T_KAGGLE", str(exe))
    monkeypatch.setenv("FAKE_KAGGLE_STORE", str(tmp_path / "store"))
    return tmp_path / "store"


def _edit(job_dir: Path, old: str, new: str) -> Path:
    p = job_dir / "job.toml"
    p.write_text(p.read_text("utf-8").replace(old, new))
    return p


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('slug = "c5t-practice-sum"', 'slug = "Bad Slug"'),
        ('owner = "practice-user"', 'owner = "../x"'),
        ("timeout_s = 600", "timeout_s = 600\npublic = true"),
        ("timeout_s = 600", "timeout_s = 600\ninternet = true"),
        ('accelerator = "NvidiaTeslaT4"', 'accelerator = "H100x8"'),
        ('script = "work.py"', 'script = "data/numbers.csv"'),
        ("timeout_s = 600", "timeout_s = 5"),
        ('inputs = ["data/numbers.csv"]', 'inputs = ["../job.toml"]'),
    ],
)
def test_unsafe_jobs_are_refused(job_dir: Path, old: str, new: str) -> None:
    with pytest.raises(JobError):
        load(_edit(job_dir, old, new))


def test_secret_files_never_go(job_dir: Path) -> None:
    (job_dir / "data" / ".env").write_text("KEY=1")
    (job_dir / "data" / "kaggle.json").write_text("{}")
    for name in (".env", "kaggle.json"):
        with pytest.raises(JobError, match="key or password"):
            load(_edit(job_dir, '"data/numbers.csv"', f'"data/{name}"'))
        _edit(job_dir, f'"data/{name}"', '"data/numbers.csv"')
    with pytest.raises(JobError):
        load(job_dir / "missing.toml")


def test_plan_and_bundle(job_dir: Path, tmp_path: Path) -> None:
    job = load(job_dir / "job.toml")
    p1 = bundle.plan(job)
    assert (
        p1["private"]
        and not p1["internet"]
        and p1["inputs"] == {"data/numbers.csv": p1["inputs"]["data/numbers.csv"]}
    )
    (job_dir / "data" / "numbers.csv").write_text("x\n9\n")
    assert bundle.plan(job)["plan_id"] != p1["plan_id"]
    data, code = bundle.build(job, tmp_path / "w")
    meta = json.loads((code / "kernel-metadata.json").read_text("utf-8"))
    assert (
        meta["is_private"] is True
        and meta["enable_internet"] is False
        and meta["machine_shape"] == "NvidiaTeslaT4"
    )
    assert meta["dataset_sources"] == ["practice-user/c5t-practice-sum-inputs"]
    assert (
        "@SCRIPT@" not in (code / "run_c5t.py").read_text("utf-8")
        and (data / "data" / "numbers.csv").is_file()
    )


def test_end_to_end_with_standin(job_dir: Path, tmp_path: Path, standin: Path, capsys) -> None:
    job, work = str(job_dir / "job.toml"), str(tmp_path / "work")
    assert main(["plan", job]) == 0
    plan_id = json.loads(capsys.readouterr().out)["plan_id"]
    assert main(["run", job, "--work", work, "--confirm", "wrong"]) == 2
    assert not (standin / "datasets").exists()
    capsys.readouterr()
    assert main(["run", job, "--work", work, "--confirm", plan_id]) == 0
    assert json.loads(capsys.readouterr().out)["dataset"] == "created"
    assert main(["fetch", job, "--work", work]) == 0
    rec = json.loads(capsys.readouterr().out)
    assert rec["status"] == "OK" and rec["kaggle_status"] == "COMPLETE"
    assert json.loads((tmp_path / "work" / "output" / "result.json").read_text("utf-8")) == {
        "sum": 6.5,
        "rows": 3,
    }
    assert (tmp_path / "work" / "receipt.json").is_file()
    (tmp_path / "work" / "output" / "result.json").write_text('{"sum": 7}')
    assert main(["verify", job, "--work", work]) == 0
    assert "differ from the run's manifest" in json.loads(capsys.readouterr().out)["reason"]
    assert main(["run", job, "--work", work, "--confirm", plan_id]) == 0
    assert json.loads(capsys.readouterr().out)["dataset"] == "new version"


def test_failing_script_and_missing_manifest(job_dir: Path, tmp_path: Path, standin: Path) -> None:
    (job_dir / "data" / "numbers.csv").write_text("x\n-5\n")
    job = load(job_dir / "job.toml")
    work = tmp_path / "work"
    data, code = bundle.build(job, work)
    plan = bundle.plan(job)
    kaggle.upload_inputs(job, data, "t")
    kaggle.wait_ready(job)
    kaggle.push(job, code)
    assert kaggle.wait_done(job) == "ERROR"
    rec = receipt.verify(plan, kaggle.download(job, work / "output"), "ERROR")
    assert (
        rec["status"] == "ERROR"
        and "script failed" in rec["reason"]
        and "Kaggle reports ERROR" in rec["reason"]
    )
    empty = tmp_path / "empty"
    empty.mkdir()
    assert receipt.verify(plan, empty, "COMPLETE")["status"] == "ERROR"


def test_waiting_and_status(job_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    job = load(job_dir / "job.toml")
    answers = iter(["RUNNING", "QUEUED", "COMPLETE"])
    monkeypatch.setattr(kaggle, "status", lambda _j: next(answers))
    slept: list[float] = []
    assert kaggle.wait_done(job, sleep=slept.append, poll_s=1) == "COMPLETE" and slept == [1, 1]
    monkeypatch.setattr(kaggle, "status", lambda _j: "RUNNING")
    with pytest.raises(JobError, match="still running"):
        kaggle.wait_done(job, sleep=lambda _s: None, poll_s=10_000)

    class Done:
        returncode, stdout, stderr = 0, "pending", ""

    monkeypatch.setattr(kaggle, "_run", lambda *_a, **_k: Done())
    with pytest.raises(JobError, match="never became ready"):
        kaggle.wait_ready(job, sleep=lambda _s: None, tries=2)
    monkeypatch.undo()
    monkeypatch.setattr(kaggle, "_run", lambda *_a, **_k: Done())
    Done.stdout = 'u/k has status "KernelWorkerStatus.RUNNING"'
    assert kaggle.status(job) == "RUNNING"
    Done.stdout = "garbled"
    with pytest.raises(JobError, match="can't read the status"):
        kaggle.status(job)
    Done.returncode, Done.stderr = 1, "403 forbidden"
    with pytest.raises(JobError, match="403"):
        kaggle.status(job)


def test_kaggle_missing(
    job_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.delenv("C5T_KAGGLE", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(kaggle.sys, "executable", str(tmp_path / "python"))
    with pytest.raises(kaggle.KaggleMissingError):
        kaggle.command()
    plan_id = bundle.plan(load(job_dir / "job.toml"))["plan_id"]
    assert (
        main(
            ["run", str(job_dir / "job.toml"), "--work", str(tmp_path / "w"), "--confirm", plan_id]
        )
        == 2
    )
    assert "KaggleMissingError" in capsys.readouterr().err
    assert os.environ.get("C5T_KAGGLE") is None
