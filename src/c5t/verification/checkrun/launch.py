"""Launch one isolated, uniquely claimed job and grade only after sandbox shutdown."""

import argparse
import hashlib
import json
import math
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from c5t.core.lock import FileLock
from c5t.verification.checkrun.baseline import TASKS
from c5t.verification.checkrun.budget import supervise
from c5t.verification.checkrun.campaign import offline, schedule, summarize
from c5t.verification.checkrun.journal import atomic
from c5t.verification.checkrun.protocol import bind_protocol, training_files, verify_release
from c5t.verification.checkrun.rehearsals import supplier_scores
from c5t.verification.checkrun.sandbox import cleanup
from c5t.verification.checkrun.worker import Worker

SUPPLIERS = ("spring", "sled", "motor", "battery", "magnet")
LOCKED = {"emps": ("m", 20, 0.00553), "tanks": ("V", 50, 0.588), "silverbox": ("V", 50, 0.00696)}


def verify(path, expected):
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected:
        raise ValueError(f"artifact mismatch: {path}")


def jobs(stage):
    if stage == "frochte":
        return [(task, arm, 1) for task in SUPPLIERS for arm in "AF"]
    if stage not in ("development", "blind"):
        raise ValueError("unknown phase")
    return list(schedule(blind=stage == "blind"))


def preflight(cfg, job):
    stage = cfg["stage"]
    if job not in jobs(stage):
        raise ValueError("invalid job")
    if stage != "development":
        verify(cfg["freeze"], cfg["freeze_sha256"])
        verify_release(cfg)
    if stage == "blind" and not cfg["tasks"][job[0]].get("license_review"):
        raise ValueError("missing dataset terms review")
    task = cfg["tasks"][job[0]]
    if stage == "blind":
        from c5t.verification.checkrun.blind import authorize

        authorize(job[0], task["license_review"])
    verify(task["grader"], task["grader_sha256"])
    if stage == "development":
        p = task["policy"]
        if (p["unit"], p["n_init"], p["tol"]) != LOCKED[job[0]]:
            raise ValueError("locked criteria differ")


def prepare(cfg, job, work):
    task, arm, _ = job
    spec = cfg["tasks"][task]
    train = work / "training"
    train.mkdir(parents=True)
    for filename in training_files(cfg["stage"], task, spec):
        source = Path(spec["training"]) / filename
        if source.is_symlink() or not source.is_file():
            raise ValueError("invalid training file")
        shutil.copyfile(source, train / filename)
    data = {
        k: cfg[k] for k in ("docker", "agent_image", "validator_image", "agent_network", "model")
    }
    if cfg.get("source_root"):
        data.update(source_root=cfg["source_root"], omlib=cfg["omlib"])
    data.update(
        stage=cfg["stage"],
        training=str(train.resolve()),
        task=task,
        arm=arm,
        token=secrets.token_hex(16),
        policy=spec["policy"],
        prompt=Path(spec["prompt"]).read_text("utf-8"),
    )
    atomic(work / "config.json", json.dumps(data).encode())
    return data


class IsolatedWorker(Worker):
    def __init__(self, work, data):
        super().__init__(
            [sys.executable, "-m", "c5t.verification.checkrun.experiment", "config.json"], work
        )
        self.data = data

    def stop(self):
        try:
            super().stop()
        finally:
            cleanup(self.data["docker"], self.data["token"])


def grade(spec, task, folder):
    verify(spec["grader"], spec["grader_sha256"])
    out = folder / "grade.json"
    subprocess.run(  # noqa: S603
        [sys.executable, str(Path(spec["grader"]).resolve()), task, str(folder), str(out)],
        check=True,
        timeout=spec.get("grade_timeout", 3600),
    )
    result = json.loads(out.read_text("utf-8"))
    if task in SUPPLIERS:
        return result
    unit, tests = TASKS.get(task, (spec.get("unit"), spec.get("tests")))
    if result["task"] != task or result["unit"] != unit or set(result["tests"]) != set(tests):
        raise ValueError("grader schema mismatch")
    return result


def offline_grade(cfg, task, folder):
    if cfg["stage"] == "blind":
        from c5t.verification.checkrun.blind_grade import grade as blind_grade

        return blind_grade(cfg, task, folder)
    if cfg["stage"] == "frochte":
        from c5t.verification.checkrun.supplier_grade import grade as supplier_grade

        return supplier_grade(cfg["tasks"][task], task, folder)
    return grade(cfg["tasks"][task], task, folder)


def execute(cfg, job):
    preflight(cfg, job)
    root = Path(cfg["root"]).resolve()
    task, arm, repeat = job
    spec = cfg["tasks"][task]
    folder = root / cfg["stage"] / f"{task}-{arm}-r{repeat}"
    with FileLock(root / "campaign", timeout_s=0, stale_s=math.inf):
        protocol = bind_protocol(cfg, task, root)
        folder.mkdir(parents=True)
        work = folder / "private"
        data = prepare(cfg, job, work)
        for name, expected in protocol["inputs"].items():
            verify(work / "training" / name, expected)
        worker = IsolatedWorker(work, data)
        saved = folder / "snapshots"
        run = supervise(worker, saved)
        run["worker_exit"] = worker.proc.returncode
        atomic(folder / "run.json", json.dumps(run).encode())
        if task in SUPPLIERS:
            rows = supplier_scores(saved, task, lambda t, f: offline_grade(cfg, t, f))
            atomic(folder / "rubric.json", json.dumps(rows, allow_nan=False).encode())
            return rows
        unit, tests = TASKS.get(task, (spec.get("unit"), spec.get("tests")))
        rows = list(
            offline(
                saved, job, run["elapsed_s"], lambda t, f: offline_grade(cfg, t, f), tests, unit
            )
        )
        summarize(rows)
        atomic(folder / "grades.json", json.dumps(rows, allow_nan=False).encode())
        return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("task")
    parser.add_argument("arm")
    parser.add_argument("repeat", type=int)
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text("utf-8"))
    print(json.dumps(execute(cfg, (args.task, args.arm, args.repeat))))


if __name__ == "__main__":
    main()
