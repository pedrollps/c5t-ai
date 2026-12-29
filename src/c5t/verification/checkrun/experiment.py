"""Configure ablation prompts and forward only trusted training results to the snapshot owner."""

import json
import sys
from pathlib import Path

from c5t.verification.checkrun.sandbox import invoke

ARMS = {
    "A": (),
    "B": ("judge",),
    "C": ("judge", "cache"),
    "D": ("judge", "cache", "gate"),
    "E": ("judge", "cache", "gate", "diagnostics"),
    "F": ("judge", "cache", "gate", "diagnostics", "tournament"),
}
FORMAT = """Return only JSON with strings model (complete Modelica source) and report (Markdown).
Do not use Markdown fences around the JSON object. Use the training files in /training. The
runner owns validation. You have 75 minutes total. Use /tmp for scratch files."""
PAIR = """Give spec with name, prior (positive defaults) and optional signed_scales.
Use one @name@ marker for each fitted Real default in model. Keep y0, dy0 and inputFile
overridable. spec.prior maps each fitted parameter name to its numeric initial value.
spec.signed_scales maps signed parameter names to positive numeric scales. Give physical units
and justify priors. The runner fits and selects."""
ENERGY = """Include energy with wrapper (a Modelica EnergyCheck class containing the single
literal marker @BENCH_INSTANCE@ in the declarations, without a semicolon. The runner inserts
the complete BenchModel instance named bm with its file and initial values. Use bm variables),
outputs (units map) and terms (in, out, stored lists).
Use top-level output identifiers with units for every term. in and out are powers, stored
contains energies. Reserve workIn and workOut for the validator. Include every source, loss
and store. Do not duplicate BenchModel in wrapper."""


def propose(cfg, features, feedback, call):
    prompt = [cfg["prompt"], FORMAT]
    if cfg.get("stage") == "frochte":
        prompt.append("Read /training/spec.md. Use the specified interfaces and full report.")
        if cfg["arm"] == "F":
            prompt.append(
                "Check component conformance, parameter units and energy conservation. "
                "Use the training receipts to revisit assumptions and document changes."
            )
        if feedback:
            prompt.append("Review and revise the structure: " + json.dumps(feedback))
        return call(cfg, "agent", "\n".join(prompt))
    if "gate" in features:
        prompt.append(PAIR)
    if "judge" in features:
        prompt.append(ENERGY)
    if feedback:
        prompt.append("Review the training evidence. Propose a distinct physical revision.")
        if "tournament" not in features:
            prompt.append('You may instead keep the current model with {"keep":true}.')
        prompt.append(json.dumps(feedback, allow_nan=False))
    return call(cfg, "agent", "\n".join(prompt))


def _request(cfg, proposals, preview):
    arm = cfg["arm"]
    request = {"policy": cfg["policy"], "task": cfg["task"], "arm": arm, "proposals": proposals}
    if "gate" in ARMS[arm] and cfg.get("stage") != "frochte":
        request["validator_image"] = cfg.get("validator_image")
        if preview:
            request["preview"] = preview
    return request


def experiment(cfg, call=invoke, emit=print):
    arm = cfg["arm"]
    features = ARMS[arm]
    proposals = []
    feedback = None
    preview = None
    for turn in range(2):
        proposal = propose(cfg, features, feedback, call)
        if turn and proposal.get("keep") is True and "tournament" not in features:
            return
        proposals.append(proposal)
        request = _request(cfg, proposals, preview)
        row = call(cfg, "validator", json.dumps(request, allow_nan=False))
        # The runner owns this field. Never take it from an agent proposal.
        preview = row.pop("preview", None)
        feedback = {"previous": proposal, "training": row["evidence"]}
        Path(f"training-{turn}.json").write_text(json.dumps(feedback, allow_nan=False), "utf-8")
        if "tournament" not in features or turn or cfg.get("stage") == "frochte":
            emit(json.dumps(row, allow_nan=False), flush=True)
        if "gate" not in features:
            proposals.clear()


if __name__ == "__main__":
    experiment(json.loads(Path(sys.argv[1]).read_text("utf-8")))
