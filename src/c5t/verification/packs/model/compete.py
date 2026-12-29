"""Run two isolated training-only Modelica fits and export the selected model and CV receipt."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from c5t.verification.packs.model.bench_model import bind, render
from c5t.verification.packs.model.modelica_path import default_session_factory
from c5t.verification.packs.model.tournament import tournament


def compete(train, proposals, policy, output, factory=default_session_factory, *, preview=None):
    record = np.genfromtxt(train, delimiter=",", names=True)
    dt = policy["dt"]
    time = np.arange(len(record)) * dt
    if not np.allclose(record["time"], time, atol=dt * 1e-3, rtol=0):
        raise ValueError("record must match the uniform sampling policy")
    first, second = proposals
    if first[1]["unit"] != second[1]["unit"]:
        raise ValueError("output units differ")
    with bind(*first, factory) as a, bind(*second, factory) as b:

        def prior_fit():
            return preview(a.simulate.cache.version) if preview else None

        u, y = record["u"], record["y"]
        if policy.get("task") == "ced":
            other = np.genfromtxt(train.with_name("high.csv"), delimiter=",", names=True)
            if not np.allclose(other["time"], np.arange(len(other)) * dt, atol=dt * 1e-3, rtol=0):
                raise ValueError("wrong second record grid")
            u, y = (u, other["u"]), (y, other["y"])
        winner, receipt = tournament(a, b, u, y, preview=prior_fit, **policy)
        receipt["work"] = {c.name: c.simulate.cache.counts() for c in (a, b)}
        source = first[0] if winner is a else second[0]
        model = render(source, receipt["final_fit"]["values"]).encode()
    receipt.update(
        model_sha256=hashlib.sha256(model).hexdigest(),
        train_sha256=hashlib.sha256(train.read_bytes()).hexdigest(),
        policy=policy,
        proposals=[
            {"sha256": hashlib.sha256(s.encode()).hexdigest(), "spec": spec}
            for s, spec in proposals
        ],
    )
    if policy.get("task") == "ced":
        receipt["high_sha256"] = hashlib.sha256(
            train.with_name("high.csv").read_bytes()
        ).hexdigest()
    payload = json.dumps(receipt, allow_nan=False, indent=2)
    output.mkdir(parents=True)
    (output / "model.mo").write_bytes(model)
    (output / "selection.json").write_text(payload, "utf-8")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("train", "policy", "pair", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    pair = [
        (
            (args.pair / f"{key}.mo").read_text("utf-8"),
            json.loads((args.pair / f"{key}.json").read_text("utf-8")),
        )
        for key in ("a", "b")
    ]
    result = compete(args.train, pair, json.loads(args.policy.read_text("utf-8")), args.output)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
