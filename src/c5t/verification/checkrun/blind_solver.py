"""Simulate one blind drive inside a network-free validator with only two initialization values."""

import json
import sys
from contextlib import redirect_stdout

import numpy as np

from c5t.verification.packs.model.bench_model import bind
from c5t.verification.packs.model.block_validation import Drive


def predict(data):
    drive = Drive(np.asarray(data["u"], float), data["dt"], data["y0"], data["dy0"])
    spec = {"name": "frozen", "prior": {}, "unit": data["unit"]}
    with bind(data["model"], spec) as candidate:
        _, values = candidate.simulate({}, drive)
    return values.tolist()


if __name__ == "__main__":
    with redirect_stdout(sys.stderr):
        answer = predict(json.load(sys.stdin))
    print(json.dumps(answer, allow_nan=False))
