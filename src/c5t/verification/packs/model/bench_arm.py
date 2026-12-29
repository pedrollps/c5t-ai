"""Enforce two physical proposals and validated delivery in the full c5t worker."""

import hashlib
import json

from c5t.verification.packs.model.compete import compete
from c5t.verification.packs.model.modelica_path import default_session_factory

PROMPT = """Use only the supplied training record. The runner owns validation and initialization.
Do not split data or select on training error. Return one physical BenchModel template with
one @name@ marker in each fitted Real parameter default. Include a JSON object with name,
unit, prior and optional signed_scales. State your mechanism and units. The runner will refit
both alternatives using identical budgets and will only keep extra parameters for at least
5% lower mean block RMSE. Total time is 75 minutes including reasoning, builds and checks."""
REVISION = """Read the transformed residuals and attribution in this training receipt.
Propose a physically distinct alternative. Justify the changed equations and explain any
suspect pattern. A flag cannot establish a pass. Keep all conservation terms."""


def _verify(model, receipts):
    expected = hashlib.sha256(model).hexdigest()
    for check in ("fit", "conservation"):
        if receipts[check]["model_sha256"] != expected:
            raise ValueError("stale judge receipt")
        if receipts[check]["status"] not in ("PASS", "FAIL", "INDETERMINATE"):
            raise ValueError("missing verdict")


def full_arm(agent, judge, train, policy, out, factory=default_session_factory):
    """Trusted runner and judge callbacks stay outside the agent's writable workspace."""
    first = agent.propose(PROMPT)
    diagnostic = judge.preview(first, free_run=True)
    second = agent.propose(REVISION + "\n" + json.dumps(diagnostic, allow_nan=False))
    selection = compete(train, [first, second], policy, out, factory)
    model = (out / "model.mo").read_bytes()
    checks = judge.verify(model, free_run=True)
    _verify(model, checks)
    (out / "checks.json").write_text(json.dumps(checks, allow_nan=False), "utf-8")
    report = agent.report(selection, checks)
    if not report.strip() or hashlib.sha256(model).hexdigest() != selection["model_sha256"]:
        raise ValueError("invalid report or changed selection")
    (out / "report.md").write_text(report, "utf-8")
    score = next(r["mean_rmse"] for r in selection["candidates"] if r["name"] == selection["kept"])
    return {"validation_rmse": score, "model": model.decode(), "report": report}
