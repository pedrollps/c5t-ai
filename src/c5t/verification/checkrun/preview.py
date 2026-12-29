"""Bind one validator-owned full-record fit to its exact training and execution inputs."""

import hashlib
import json


def signature(request, train):
    """Only the runner can supply the previous validator response across turns."""
    context = [
        "scaled-least-squares-v1",
        request.get("validator_image"),
        request["arm"],
        request["task"],
        request["policy"],
        request["proposals"][0],
        hashlib.sha256(train.read_bytes()).hexdigest(),
    ]
    if request["task"] == "ced":
        for name in ("high.csv", "high_u.txt"):
            context.append(hashlib.sha256(train.with_name(name).read_bytes()).hexdigest())
    table = train.with_name("train_u.txt")
    if table.exists():
        context.append(hashlib.sha256(table.read_bytes()).hexdigest())

    def key(row):
        # Preserve parameter order. Changing optimizer coordinates can change a fit.
        raw = json.dumps([context, row], allow_nan=False).encode()
        return hashlib.sha256(raw).hexdigest()

    def match(version, fitted=None):
        if fitted is not None:
            return {"key": key(fitted), "fit": fitted}
        ticket = request.get("preview") or {}
        row = ticket.get("fit")
        if not context[0] or not row or row.get("tool_version") != version:
            return None
        if ticket.get("key") != key(row):
            return None
        return {k: row[k] for k in ("values", "evaluations", "converged", "objective")}

    return match
