"""Replay one archived Modelica structure against training data inside a training-only sandbox."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from c5t.verification.checkrun.baseline import EXPECTED
from c5t.verification.packs.data.free_run import diagnose
from c5t.verification.packs.model.bench_model import bind
from c5t.verification.packs.model.block_validation import Drive, validate_blocks
from c5t.verification.packs.model.modelica_path import default_session_factory
from c5t.verification.packs.model.tournament import fit


def replay(name, source, train, policy, factory=default_session_factory):
    task = EXPECTED[name]
    dt = policy["dt"]
    n_init = 20 if task == "emps" else 50
    data = np.genfromtxt(train, delimiter=",", names=True)
    u, y = data["u"], data["y"]
    t = np.arange(len(y)) * dt
    if not np.allclose(data["time"], t, rtol=0, atol=0.001 * dt) or not np.isfinite(y).all():
        raise ValueError("bad training record")
    spec = {"name": name, "unit": policy["unit"], "prior": {}}
    with bind(source.decode(), spec, factory) as model:
        _, pred = model.simulate({}, Drive(u, dt, float(y[0]), float((y[1] - y[0]) / dt)))
    result = diagnose(
        t, y - pred, {"u": u}, pred, task=task, resonance_hz=policy.get("resonance_hz")
    )
    return {
        "name": name,
        "suspect": result["suspect"],
        "diagnostic": result,
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "n_init": n_init,
        "train_sha256": hashlib.sha256(train.read_bytes()).hexdigest(),
    }


def refit(receipt, template, spec, train, policy, factory=default_session_factory):
    """Use a reviewed template with independent priors. Never reuse whole-record fitted values."""
    if hashlib.sha256(train.read_bytes()).hexdigest() != receipt["train_sha256"]:
        raise ValueError("changed training file")
    if spec["source_sha256"] != receipt["source_sha256"]:
        raise ValueError("wrong template binding")
    data = np.genfromtxt(train, delimiter=",", names=True)
    n = receipt["n_init"]
    with bind(template, spec, factory) as candidate:

        def calibrate(x, target, period, _seed):
            r = fit(
                candidate, x, target, period, n, policy["scale"], policy["lam"], policy["budget"]
            )
            return lambda drive: candidate.simulate(r["values"], drive)

        cv = validate_blocks(
            data["u"], data["y"], policy["dt"], n, calibrate, task=EXPECTED[receipt["name"]]
        )
    return (
        receipt
        | cv
        | {
            "spec": spec,
            "policy": policy,
            "template_sha256": hashlib.sha256(template.encode()).hexdigest(),
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(EXPECTED))
    for field in ("source", "train", "policy", "output"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--pair", type=Path, help="reviewed template directory for fold refits")
    args = parser.parse_args()
    policy = json.loads(args.policy.read_text("utf-8"))
    result = replay(args.name, args.source.read_bytes(), args.train, policy)
    if args.pair:
        spec = json.loads((args.pair / "spec.json").read_text("utf-8"))
        template = (args.pair / "template.mo").read_text("utf-8")
        result = refit(result, template, spec, args.train, policy)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, allow_nan=False, indent=2)


if __name__ == "__main__":
    main()
