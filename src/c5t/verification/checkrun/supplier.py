"""Validate supplier deliveries against public fitting experiments in an isolated worker."""

import hashlib
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

from c5t.verification.packs.model.modelica_path import ModelicaModel, run_modelica
from c5t.verification.packs.model.resample import resample
from c5t.verification.packs.model.solver import SolverSettings


def experiment(source, spec, simulate=run_modelica):
    file = Path("/training") / spec["file"]
    if file.parent != Path("/training") or "validation" in file.name.lower():
        raise ValueError("expected allowlisted fitting data")
    data = np.genfromtxt(file, delimiter=",", names=True)
    time = data["time"]
    if time[0] != 0 or np.any(np.diff(time) <= 0):
        raise ValueError("invalid experiment time")
    outputs = spec["outputs"]
    units = {k: v["unit"] for k, v in outputs.items()}
    model = ModelicaModel(spec["class"], source, units, {}, {})
    settings = SolverSettings(float(time[-1]), len(time), rtol=1e-6)
    result = simulate(model, {}, settings)
    errors = {}
    for name, signal in outputs.items():
        target = data[signal["column"]]
        fitted = resample(result.time, result.output(name), time)
        scale = float(signal["scale"])
        if not 0 < scale < np.inf:
            raise ValueError("invalid residual scale")
        errors[name] = float(np.sqrt(np.mean(((target - fitted) / scale) ** 2)))
    return {"file": file.name, "errors": errors, "solver": result.meta.to_dict()}


def validate(req):
    row = req["proposals"][-1]
    source = Path("model.mo").resolve()
    source.write_text(row["model"], "utf-8")
    if not row["report"].strip():
        raise ValueError("missing supplier report")
    evidence = {"sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    runs = [experiment(source, case) for case in req["policy"]["experiments"]]
    values = [v for r in runs for v in r["errors"].values()]
    if not values or not np.isfinite(values).all():
        raise ValueError("no finite public fit score")
    if req["arm"] == "F":
        evidence["training_only"] = runs
    return dict(
        model=row["model"],
        report=row["report"],
        validation_rmse=float(np.mean(values)),
        evidence=evidence,
    )


if __name__ == "__main__":
    with redirect_stdout(sys.stderr):
        answer = validate(json.load(sys.stdin))
    print(json.dumps(answer, allow_nan=False))
