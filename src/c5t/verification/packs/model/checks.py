"""Checks the judge calls: each takes the JSON input and returns a CheckResult.

Rules followed (plan section 2, rule 17, and stage 4):
- a run is evidence, never a verdict: PASS only when it matches a reference;
- no reference: INDETERMINATE;
- two paths agreeing helps, but alone is not PASS;
- tightening the solver must not change the verdict, otherwise INDETERMINATE;
- a missing tool is SKIPPED when the input says optional, otherwise FAIL.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from c5t.verification.packs.model.compare import Comparison, Tolerance, compare_series
from c5t.verification.packs.model.locked import bind, family
from c5t.verification.packs.model.outcome import result as _result
from c5t.verification.packs.model.reference import REFERENCES, Reference
from c5t.verification.packs.model.result import (
    CheckResult,
    ModelRunError,
    SimResult,
    Status,
    ToolMissingError,
)
from c5t.verification.packs.model.runner import (
    Context,
    RunRequest,
    default_context,
    execute,
    parse_request,
)

Check = Callable[[Mapping[str, Any], Context | None], CheckResult]


def decide(first_within: bool, tightened_within: bool) -> tuple[Status, str]:
    """Verdict from the run at the requested settings and at tightened settings."""
    if first_within and tightened_within:
        return Status.PASS, "matches the reference at the requested and tightened settings"
    if not first_within and not tightened_within:
        return Status.FAIL, "differs from the reference beyond the tolerance"
    return Status.INDETERMINATE, "verdict changed when the solver was tightened"


def check_reference(data: Mapping[str, Any], ctx: Context | None = None) -> CheckResult:
    """``model.reference``: run one path and judge one output against a reference."""
    ctx = ctx or default_context()
    optional = bool(data.get("optional", False))
    try:
        req = parse_request(data)
        output = str(data["output"])
        ref, tol = parse_reference(data, req.model, output)
        first = execute(req, req.settings, ctx)
    except (KeyError, ValueError, TypeError) as exc:
        return _input_error(exc)
    except (ToolMissingError, ModelRunError) as exc:
        return _run_error(exc, optional)
    evidence = {"run": summary(first, output)}
    if ref is None:
        return _result(
            None,
            first.units.get(output, ""),
            Status.INDETERMINATE,
            evidence,
            "no locked reference: a run is evidence only",
        )
    try:
        return _judge_with_tightening(req, ctx, first, output, ref, tol, evidence)
    except (KeyError, ValueError) as exc:
        return _input_error(exc)


def _judge_with_tightening(
    req: RunRequest,
    ctx: Context,
    first: SimResult,
    output: str,
    ref: Reference,
    tol: Tolerance,
    evidence: dict[str, Any],
) -> CheckResult:
    unit = first.units[output]
    cmp_first = against_reference(first, output, ref, tol)
    evidence |= {"reference": _ref_info(ref, tol), "comparison": cmp_first.to_dict()}
    try:
        tight = execute(req, req.settings.tightened(), ctx)
    except (ToolMissingError, ModelRunError) as exc:
        return _result(
            cmp_first.max_abs_error,
            unit,
            Status.INDETERMINATE,
            evidence,
            f"tightened run failed: {exc}",
        )
    cmp_tight = against_reference(tight, output, ref, tol)
    evidence |= {
        "tightened_run": summary(tight, output),
        "tightened_comparison": cmp_tight.to_dict(),
    }
    status, reason = decide(cmp_first.within, cmp_tight.within)
    return _result(cmp_first.max_abs_error, unit, status, evidence, reason)


def check_paths_agree(data: Mapping[str, Any], ctx: Context | None = None) -> CheckResult:
    """``model.paths_agree``: run the same model on two or more paths and compare them."""
    ctx = ctx or default_context()
    optional = bool(data.get("optional", False))
    try:
        paths = list(data.get("paths") or ["python", "modelica"])
        if len(paths) < 2:
            raise ValueError("paths needs at least two entries")
        output = str(data["output"])
        agree_tol = Tolerance(**dict(data.get("agree") or {}))
        requests = [parse_request(data, path=p) for p in paths]
        ref, ref_tol = parse_reference(data, requests[0].model, output)
        runs = [execute(r, r.settings, ctx) for r in requests]
    except (KeyError, ValueError, TypeError) as exc:
        return _input_error(exc)
    except (ToolMissingError, ModelRunError) as exc:
        return _run_error(exc, optional)
    return _judge_agreement(runs, output, agree_tol, ref, ref_tol)


def _judge_agreement(
    runs: list[SimResult],
    output: str,
    agree_tol: Tolerance,
    ref: Reference | None,
    ref_tol: Tolerance | None,
) -> CheckResult:
    base = runs[0]
    pairs = [
        compare_series(base.time, r.output(output), base.output(output), agree_tol)
        for r in runs[1:]
    ]
    worst = max(c.max_abs_error for c in pairs)
    evidence: dict[str, Any] = {
        "runs": [summary(r, output) for r in runs],
        "agreement": [c.to_dict() for c in pairs],
    }
    unit = base.units[output]
    if not all(c.within for c in pairs):
        return _result(worst, unit, Status.FAIL, evidence, "paths disagree beyond the tolerance")
    if ref is None or ref_tol is None:
        reason = "paths agree, but agreement without a locked reference is not PASS"
        return _result(worst, unit, Status.INDETERMINATE, evidence, reason)
    status, reason = _agreed_runs_against_reference(runs, output, ref, ref_tol, evidence)
    return _result(worst, unit, status, evidence, reason)


def _agreed_runs_against_reference(
    runs: list[SimResult],
    output: str,
    ref: Reference,
    tol: Tolerance,
    evidence: dict[str, Any],
) -> tuple[Status, str]:
    comparisons = [against_reference(r, output, ref, tol) for r in runs]
    evidence["reference"] = _ref_info(ref, tol)
    evidence["reference_comparison"] = [c.to_dict() for c in comparisons]
    if all(c.within for c in comparisons):
        return Status.PASS, "paths agree and match the reference"
    return Status.FAIL, "paths agree but differ from the reference beyond the tolerance"


def parse_reference(
    data: Mapping[str, Any], model: str, output: str
) -> tuple[Reference | None, Tolerance | None]:
    """Reference and tolerance from the input, or (None, None) when there is none."""
    spec = data.get("reference")
    if not spec:
        return None, None
    name = str(spec["name"])
    if name not in REFERENCES:
        raise ValueError(f"unknown reference {name!r}; known: {sorted(REFERENCES)}")
    ref = REFERENCES[name]
    if ref.model not in (model, family(model)):
        raise ValueError(f"reference {name!r} is for model {ref.model!r}, not {model!r}")
    if spec.get("params"):
        ref = bind(ref, spec["params"])
    if output not in ref.outputs:
        raise ValueError(f"reference {name!r} has no output {output!r}")
    tol = Tolerance(
        abs_tol=float(spec.get("abs_tol", 0.0)), rel_tol=float(spec.get("rel_tol", 0.0))
    )
    return ref, tol


def against_reference(result: SimResult, output: str, ref: Reference, tol: Tolerance) -> Comparison:
    expected = ref.fn(result.time, result.meta.params)[output]
    return compare_series(result.time, result.output(output), expected, tol)


def summary(result: SimResult, output: str) -> dict[str, Any]:
    values = result.output(output)
    return {
        "meta": result.meta.to_dict(),
        "output": output,
        "unit": result.units[output],
        "n_points": int(values.size),
        "t_end": float(result.time[-1]),
        "final_value": float(values[-1]),
    }


def _ref_info(ref: Reference, tol: Tolerance | None) -> dict[str, Any]:
    tol_dict = {"abs_tol": tol.abs_tol, "rel_tol": tol.rel_tol} if tol else {}
    return {"name": ref.name, "statement": ref.statement, "tolerance": tol_dict}


def _input_error(exc: Exception) -> CheckResult:
    return _result(None, "", Status.FAIL, {"error": type(exc).__name__}, f"bad input: {exc}")


def _run_error(exc: Exception, optional: bool) -> CheckResult:
    evidence = {"error": type(exc).__name__}
    if isinstance(exc, ToolMissingError):
        status = Status.SKIPPED if optional else Status.FAIL
        return _result(None, "", status, evidence, f"tool missing: {exc}")
    return _result(None, "", Status.FAIL, evidence, f"model did not run: {exc}")


CHECKS: dict[str, Check] = {
    "model.reference": check_reference,
    "model.paths_agree": check_paths_agree,
}
