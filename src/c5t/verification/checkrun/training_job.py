"""Evaluate submitted lab candidates inside a network-free training container."""

import hashlib
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

from c5t.verification.checkrun.energy_start import initialized
from c5t.verification.checkrun.experiment import ARMS
from c5t.verification.checkrun.preview import signature
from c5t.verification.checkrun.training_judge import conservation, residual
from c5t.verification.packs.model.bench_model import bind, render
from c5t.verification.packs.model.block_validation import Drive, validate_blocks
from c5t.verification.packs.model.compete import compete
from c5t.verification.packs.model.tournament import fit


def select(train, rows, policy, task, record, preview=None):
    pair = [(r["model"], dict(r["spec"], unit=policy["unit"])) for r in rows]
    options = {k: policy[k] for k in ("dt", "n_init", "scale", "lam", "budget")}
    if task in {"emps", "tanks", "silverbox", "ced"}:
        options["task"] = task
    if len(pair) == 2:
        dest = Path("selected")
        receipt = compete(train, pair, options, dest, preview=preview)
        index = next(i for i, r in enumerate(rows) if r["spec"]["name"] == receipt["kept"])
        return (dest / "model.mo").read_text("utf-8"), rows[index], receipt
    options.pop("task", None)
    with bind(*pair[0]) as candidate:
        x, y = record["u"], record["y"]
        if task == "ced":
            high = np.genfromtxt(train.with_name("high.csv"), delimiter=",", names=True)
            x, y = (x, high["u"]), (y, high["y"])
        receipt = fit(candidate, x, y, **options)
        receipt["tool_version"] = candidate.simulate.cache.version
        receipt["work"] = candidate.simulate.cache.counts()
    return render(pair[0][0], receipt["values"]), rows[0], receipt


def evaluate(model, policy, task, data, cache):
    dt = policy["dt"]
    u, y = data["u"], data["y"]
    spec = {"unit": policy["unit"], "name": "delivery", "prior": {}}
    with bind(model, spec) as c:

        def predict(drive):
            if not cache:
                c.simulate.cache.close()
            return c.simulate({}, drive)

        splits = task if task in {"emps", "tanks", "silverbox"} else None
        score = validate_blocks(u, y, dt, policy["n_init"], lambda *_: predict, task=splits)
        drive = Drive(u, dt, float(y[0]), float((y[1] - y[0]) / dt))
        _, pred = predict(drive)
    return score, pred


def _read(train, policy):
    data = np.genfromtxt(train, delimiter=",", names=True)
    times = data["time"]
    if not np.allclose(
        times, np.arange(len(data)) * policy["dt"], rtol=0, atol=policy["dt"] * 0.001
    ):
        raise ValueError("wrong sample time")
    return data


def _assess(model, policy, task, data, train, features, row):
    evidence = {}
    times = data["time"]
    scores, pred = evaluate(model, policy, task, data, "cache" in features)
    evidence["fixed_model_blocks"] = scores
    evidence["model_sha256"] = hashlib.sha256(model.encode()).hexdigest()
    if "judge" in features:
        evidence["fit"] = residual(train, policy, task, "diagnostics" in features, times, pred)
        evidence["conservation"] = conservation(
            model,
            initialized(row["energy"], train, data, policy["dt"]),
            (len(data) - 1) * policy["dt"],
            len(data),
            integrated=task == "silverbox",
        )
    return evidence


def validate(req, train):
    features = ARMS[req["arm"]]
    policy, task, rows = req["policy"], req["task"], req["proposals"]
    paths = [train, train.with_name("high.csv")] if task == "ced" else [train]
    records = [_read(path, policy) for path in paths]
    data = records[0]
    row = rows[-1]
    model = row["model"]
    evidence = {}
    ticket = {}
    if "gate" in features:
        match = signature(req, train)
        model, row, evidence["selection"] = select(train, rows, policy, task, data, match)
        if len(rows) == 1 and req.get("validator_image"):
            ticket["preview"] = match(None, evidence["selection"])
    evaluations = [
        _assess(model, policy, task, d, path, features, row)
        for d, path in zip(records, paths, strict=True)
    ]
    evidence.update(evaluations[0])
    if task == "ced":
        evidence["high"] = evaluations[1]
    score = sum(r["fixed_model_blocks"]["mean_rmse"] for r in evaluations) / len(evaluations)
    report = row["report"]
    if not report.strip():
        raise ValueError("empty report")
    report += "\n\n## Runner evidence\n\n```json\n" + json.dumps(evidence, indent=2) + "\n```\n"
    return {
        **ticket,
        "model": model,
        "report": report,
        "validation_rmse": score,
        "evidence": evidence,
    }


if __name__ == "__main__":
    with redirect_stdout(sys.stderr):
        result = validate(json.load(sys.stdin), Path("/training/train.csv"))
    print(json.dumps(result, allow_nan=False))
