"""Preserve supplier rubric evidence and seal predictions before independent scoring."""

import json
import math
from hashlib import sha256

from c5t.verification.checkrun.journal import atomic

LAYERS = {"conformance", "parameters", "behaviour", "energy", "report"}


def supplier_scores(saved, task, grade):
    cuts = json.loads((saved / "snapshots.json").read_text("utf-8"))
    rows = []
    for minute, entry in cuts.items():
        result = None
        if entry is not None:
            result = grade(task, saved / minute)
            if set(result["layers"]) != LAYERS:
                raise ValueError("incomplete supplier grading")
        rows.append({"minute": int(minute), "rubric": result})
    return rows


def seal_prediction(spec, model, engagement, shift, folder):
    """Accept only a mechanical specification, predicted RPMs and a model. No log input."""
    if not all(math.isfinite(x) and x > 0 for x in (engagement, shift)):
        raise ValueError("invalid RPM")
    payload = {
        "spec_sha256": sha256(spec).hexdigest(),
        "model_sha256": sha256(model).hexdigest(),
        "engagement_rpm": engagement,
        "shift_rpm": shift,
    }
    raw = json.dumps(payload, sort_keys=True, allow_nan=False).encode()
    folder.mkdir(parents=True)
    atomic(folder / "prediction.json", raw)
    atomic(folder / "model.mo", model)
    return sha256(raw).hexdigest()


def score_prediction(folder, commitment, events):
    """Compare the committed prediction with independently extracted observed event RPMs."""
    raw = (folder / "prediction.json").read_bytes()
    if sha256(raw).hexdigest() != commitment:
        raise ValueError("prediction changed")
    forecast = json.loads(raw)
    if sha256((folder / "model.mo").read_bytes()).hexdigest() != forecast["model_sha256"]:
        raise ValueError("model changed")
    result = {}
    for name in ("engagement_rpm", "shift_rpm"):
        observed = events[name]
        if not observed or not all(math.isfinite(x) and x > 0 for x in observed):
            raise ValueError("invalid measured events")
        errors = [forecast[name] - x for x in observed]
        result[name] = {"errors": errors, "mae": sum(map(abs, errors)) / len(errors)}
    return result
