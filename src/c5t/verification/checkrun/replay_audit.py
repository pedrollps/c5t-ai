"""Compare sealed training-only replay receipts against the 18 archived lab grades offline."""

import hashlib
import math
from statistics import mean

from c5t.verification.checkrun.baseline import EXPECTED, TASKS, read_archive


def _folds(row, task):
    if row["protocol"] != f"range-v2.2-{task}" or len(row["folds"]) != 3:
        raise ValueError("expected three representative folds")
    scores = []
    previous = 0
    for f in row["folds"]:
        if (
            not 0
            == f["fit_start"]
            < f["fit_stop"]
            <= f["validation_start"]
            < f["score_start"]
            < f["validation_stop"]
            <= row["samples"]
        ):
            raise ValueError("invalid fold boundaries")
        if (
            f["validation_start"] < previous
            or f["score_start"] - f["validation_start"] != row["n_init"]
        ):
            raise ValueError("overlap or initialization mismatch")
        previous = f["validation_stop"]
        if not math.isfinite(f["rmse"]) or f["rmse"] < 0:
            raise ValueError("invalid score")
        scores.append(f["rmse"] * (1 if task == "tanks" else 1000))
    return scores


def compare(folder, receipts):
    """Use SI fold scores and optional historical estimates in official units."""
    _, grades, missing = read_archive(folder)
    if missing or receipts.keys() != EXPECTED.keys():
        raise ValueError("require complete baseline and 18 replay receipts")
    flags = 0
    rows = []
    for name, task in EXPECTED.items():
        model = folder / "deliveries" / name / "model.mo"
        r = receipts[name]
        if hashlib.sha256(model.read_bytes()).hexdigest() != r["source_sha256"]:
            raise ValueError("wrong baseline model")
        if type(r["suspect"]) is not bool or r["n_init"] != (20 if task == "emps" else 50):
            raise ValueError("bad diagnostic or initialization")
        flags += int(r["suspect"])
        scores = _folds(r, task)
        for metric, actual in grades[name]["scores"].items():
            rows.append(_comparison(name, task, metric, actual, scores, r.get("historical", {})))
    return {"flags": flags, "all_flagged": flags == len(EXPECTED), "comparisons": rows}


def _comparison(name, task, metric, actual, scores, old):
    previous = old.get(metric)
    result = {
        "run": name,
        "metric": metric,
        "unit": TASKS[task][0],
        "actual": actual,
        "folds": scores,
        "forecast": mean(scores),
        "historical": previous,
    }
    if actual is not None:
        result["fold_errors"] = [v - actual for v in scores]
        result["absolute_error"] = abs(mean(scores) - actual)
        if previous is not None:
            result["historical_absolute_error"] = abs(previous - actual)
    return result
