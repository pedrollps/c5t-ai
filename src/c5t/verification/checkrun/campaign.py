"""Plan serial benchmark jobs and summarize offline snapshot grades by task and test."""

import hashlib
import json
import math
from collections import defaultdict
from statistics import mean, median

from c5t.verification.checkrun.budget import CUTS


def schedule(*, blind=False):
    tasks = ("ced", "wiener_hammerstein") if blind else ("emps", "tanks", "silverbox")
    for repeat in range(1, 4):
        configs = "AF" if blind or repeat > 1 else "ABCDEF"
        for task in tasks:
            for arm in configs:
                yield task, arm, repeat


def summarize(rows):
    groups = defaultdict(list)
    seen = set()
    for row in rows:
        key = tuple(row[k] for k in ("task", "arm", "test", "unit", "minute"))
        ident = (*key, row["repeat"])
        if ident in seen or row["minute"] * 60 not in CUTS:
            raise ValueError("duplicate grade or invalid cutoff")
        seen.add(ident)
        value = row["rmse"]
        if value is not None and not (math.isfinite(value) and value >= 0):
            raise ValueError("invalid score")
        groups[key].append(row)
    return [_stats(k, rs) for k, rs in sorted(groups.items())]


def _stats(key, rows):
    values = [r["rmse"] for r in rows if r["rmse"] is not None]
    return {
        "task": key[0],
        "arm": key[1],
        "test": key[2],
        "unit": key[3],
        "minute": key[4],
        "runs": len(rows),
        "failures": len(rows) - len(values),
        "mean_elapsed_s": mean(r["elapsed_s"] for r in rows),
        **{fn.__name__: fn(values) if values else None for fn in (min, median, mean, max)},
    }


def offline(root, job, elapsed_s, grade, tests, unit):
    """Grade identical snapshots once after shutdown. Count missing deliveries."""
    task, arm, repeat = job
    manifest = json.loads((root / "snapshots.json").read_text("utf-8"))
    memo = {}
    for cut in CUTS:
        minute = cut // 60
        folder = root / str(minute)
        model = folder / "model.mo"
        scores = {}
        entry = manifest[str(minute)]
        if entry is not None:
            key = model.read_bytes()
            _verify(entry, cut, key, (folder / "report.md").read_bytes())
            if key not in memo:
                memo[key] = grade(task, folder)["tests"]
            scores = memo[key]
        for test in tests:
            yield {
                "task": task,
                "arm": arm,
                "repeat": repeat,
                "test": test,
                "minute": minute,
                "elapsed_s": elapsed_s,
                "unit": unit,
                "rmse": scores.get(test, {}).get("rmse"),
            }


def _verify(entry, cut, model, report):
    if not 0 <= entry["accepted_s"] < cut:
        raise ValueError("snapshot outside cutoff")
    for name, data in (("model", model), ("report", report)):
        if not data.strip() or entry.get(name + "_sha256") != hashlib.sha256(data).hexdigest():
            raise ValueError(f"missing or mismatched snapshot digest for {name}")


def run_development(root, job, worker, grade, tests, unit):
    """Claim one immutable job directory before starting. Reject duplicates across processes."""
    from c5t.core.lock import FileLock
    from c5t.verification.checkrun.budget import supervise

    if job not in schedule():
        raise ValueError("unknown development job")
    task, arm, repeat = job
    folder = root / f"{task}-{arm}-r{repeat}"
    with FileLock(root / "campaign", timeout_s=0, stale_s=math.inf):
        run = supervise(worker, folder)
        (folder / "run.json").write_text(json.dumps(run), "utf-8")
        rows = list(offline(folder, job, run["elapsed_s"], grade, tests, unit))
        summarize(rows)
        (folder / "grades.json").write_text(json.dumps(rows, allow_nan=False), "utf-8")
    return rows
