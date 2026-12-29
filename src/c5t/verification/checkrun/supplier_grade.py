"""Invoke an operator-pinned upstream grader and retain every original supplier layer."""

import hashlib
import json
import subprocess
from pathlib import Path

TASK_IDS = dict(spring="task1", sled="task2", motor="task3", battery="task4", magnet="task5")
FIELDS = dict(conformance="V1", parameters="V2", behaviour="V3", energy="V4", report="report")


def normalize(task, raw):
    if raw.get("task") != TASK_IDS[task] or not {"V1", "V2", "V3", "report"}.issubset(raw):
        raise ValueError("wrong task or missing upstream grade layers")
    missing = {"passed": None, "reason": "not returned by upstream grader"}
    return dict(task=task, layers={k: raw.get(v, missing) for k, v in FIELDS.items()}, upstream=raw)


def grade(spec, task, folder):
    grader = Path(spec["grader"]).resolve()
    if hashlib.sha256(grader.read_bytes()).hexdigest() != spec["grader_sha256"]:
        raise ValueError("upstream grader changed")
    output = folder.resolve() / "upstream.json"
    if output.exists():
        raise FileExistsError(output)
    tokens = {"task": TASK_IDS[task], "delivery": str(folder.resolve()), "out": str(output)}
    args = [str(grader), *[arg.format(**tokens) for arg in spec["arguments"]]]
    with (folder / "grader.log").open("xb") as log:
        subprocess.run(args, check=True, timeout=3600, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603
    receipt = normalize(task, json.loads(output.read_text()))
    (folder / "grade.json").write_text(json.dumps(receipt, allow_nan=False))
    return receipt
