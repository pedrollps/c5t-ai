"""Score sealed lab snapshots offline, keeping test targets out of the simulation container."""

import hashlib
import json
import secrets
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from c5t.verification.checkrun.blind import FORMATS, score
from c5t.verification.checkrun.sandbox import cleanup, command


def isolated(cfg, request):
    with TemporaryDirectory() as empty:
        token = secrets.token_hex(16)
        args = command(dict(cfg, training=empty, token=token), "validator")
        args[-1] = "c5t.verification.checkrun.blind_solver"
        try:
            run = subprocess.run(  # noqa: S603 (fixed isolated validator)
                args,
                input=json.dumps(request, allow_nan=False),
                text=True,
                stdout=subprocess.PIPE,
                check=True,
                timeout=3600,
            )
        finally:
            cleanup(cfg["docker"], token)
        return json.loads(run.stdout.strip().splitlines()[-1])


def grade(cfg, task, folder, simulate=isolated):
    spec = cfg["tasks"][task]
    dt = spec["policy"]["dt"]
    result = {"task": task, "unit": FORMATS[task][3], "tests": {}}
    model = (folder / "model.mo").read_text()
    for label in FORMATS[task][1]:
        path = Path(spec["private"]) / (label + ".npz")
        if hashlib.sha256(path.read_bytes()).hexdigest() != spec["locked"][label]:
            raise ValueError("sealed test changed")
        with np.load(path, allow_pickle=False) as record:
            u, y = record["u"], record["y"]
        req = dict(
            model=model,
            unit=spec["policy"]["unit"],
            dt=dt,
            u=u.tolist(),
            y0=float(y[0]),
            dy0=float((y[1] - y[0]) / dt),
        )
        try:
            answer = {"rmse": score(task, y, simulate(cfg, req))}
        except (ValueError, subprocess.SubprocessError) as exc:
            answer = {"error": type(exc).__name__, "rmse": None}
        result["tests"][label] = answer
    (folder / "grade.json").write_text(json.dumps(result, allow_nan=False))
    return result
