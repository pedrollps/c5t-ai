"""``optimization.morris``: Morris effects on a simulated output vs the analytic derivative.

For each varied parameter the estimate mu_i / (ub_i - lb_i) must agree with the
analytic partial derivative at the box centre. Order of the verdict:
1. the output is undefined somewhere in the box: INDETERMINATE;
2. effects too spread out to stand for a derivative (sigma_i > max_sigma_ratio
   * mu*_i): INDETERMINATE, the box is too wide;
3. every estimate within tolerance at the requested and at tightened solver
   settings: PASS; none of the two runs within: FAIL; verdict changes:
   INDETERMINATE.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from c5t.verification.packs.optimization.morris_run import MorrisOptions, MorrisRun, run_morris
from c5t.verification.packs.optimization.problems import MODELS, Output, SensitivityModel
from c5t.verification.packs.optimization.result import (
    CheckResult,
    ModelRunError,
    Status,
    ToolMissingError,
)
from c5t.verification.packs.optimization.solver import SolverSettings
from c5t.verification.packs.optimization.tools_info import determinism, input_hash, tool
from c5t.verification.packs.optimization.verdict import (
    input_error,
    merge_params,
    stability,
    tolerance,
    tool_missing,
    within,
)


@dataclass(frozen=True)
class MorrisRequest:
    model: SensitivityModel
    output: Output
    nominal: dict[str, float]
    bounds: dict[str, tuple[float, float]]
    settings: SolverSettings
    opts: MorrisOptions
    agree: tuple[float, float]
    max_sigma_ratio: float


def _bounds(data: Mapping[str, Any], nominal: Mapping[str, float]):
    vary = list(data.get("vary") or ["m", "k", "d"])
    unknown = set(vary) - set(nominal)
    if unknown or not vary:
        raise ValueError(f"vary must name known parameters, got {vary}")
    rel = float(dict(data.get("box") or {}).get("rel", 0.005))
    if not 0.0 < rel < 0.5:
        raise ValueError("box.rel must be between 0 and 0.5")
    bounds = {}
    for name in vary:
        lo, hi = sorted((nominal[name] * (1 - rel), nominal[name] * (1 + rel)))
        if lo == hi:
            raise ValueError(f"parameter {name} is zero: a relative box has no width")
        bounds[name] = (lo, hi)
    return bounds


def parse(data: Mapping[str, Any], models: Mapping[str, SensitivityModel]) -> MorrisRequest:
    name = str(data.get("model", "msd"))
    if name not in models:
        raise ValueError(f"unknown model {name!r}; known: {sorted(models)}")
    model = models[name]
    out_name = str(data.get("output", "overshoot"))
    if out_name not in model.outputs:
        raise ValueError(f"unknown output {out_name!r}; known: {sorted(model.outputs)}")
    nominal = merge_params(model.defaults, data.get("params"))
    ratio = float(dict(data.get("linearity") or {}).get("max_sigma_ratio", 0.1))
    return MorrisRequest(
        model=model,
        output=model.outputs[out_name],
        nominal=nominal,
        bounds=_bounds(data, nominal),
        settings=SolverSettings.from_dict(data.get("solver")),
        opts=MorrisOptions.from_dict(data.get("morris")),
        agree=tolerance(data.get("agree"), 1e-12, 0.005),
        max_sigma_ratio=ratio,
    )


def check_morris(
    data: Mapping[str, Any], models: Mapping[str, SensitivityModel] | None = None
) -> CheckResult:
    optional = bool(data.get("optional", False))
    evidence: dict[str, Any] = {"input_hash": input_hash(data), "determinism": determinism()}
    try:
        req = parse(data, models or MODELS)
        evidence |= _request_evidence(req)
        evidence["tools"] = [tool("SALib"), tool("scipy")]
        gradient = req.output.gradient(req.nominal)
        first = _run(req, req.settings)
    except (KeyError, ValueError, TypeError) as exc:
        return input_error(exc, evidence)
    except ToolMissingError as exc:
        return tool_missing(exc, optional, evidence)
    except ModelRunError as exc:
        reason = f"output undefined in the box: {exc}"
        return CheckResult(None, "1", Status.INDETERMINATE, evidence, reason)
    table = compare(req, first, gradient)
    evidence |= {"morris": first.to_dict(), "comparison": table}
    return _judge(req, gradient, table, evidence)


def _request_evidence(req: MorrisRequest) -> dict[str, Any]:
    units = req.model.param_units
    return {
        "model": req.model.name,
        "output": {"name": req.output.name, "unit": req.output.unit},
        "nominal": req.nominal,
        "param_units": {k: units[k] for k in req.nominal},
        "bounds": {k: list(v) for k, v in req.bounds.items()},
        "solver": req.settings.to_dict(),
        "morris_options": vars(req.opts).copy(),
        "agree": {"abs_tol": req.agree[0], "rel_tol": req.agree[1]},
        "max_sigma_ratio": req.max_sigma_ratio,
    }


def _run(req: MorrisRequest, settings: SolverSettings) -> MorrisRun:
    def func(varied: dict[str, float]) -> float:
        return req.output.simulate(req.nominal | varied, settings)

    return run_morris(func, req.bounds, req.opts)


def compare(req: MorrisRequest, run: MorrisRun, gradient: Mapping[str, float]) -> list[dict]:
    """One row per varied parameter: estimate, analytic derivative, error, spread."""
    rows = []
    for i, name in enumerate(run.names):
        lo, hi = req.bounds[name]
        estimate = run.mu[i] / (hi - lo)
        exact = gradient[name]
        rows.append(
            {
                "param": name,
                "unit": f"{req.output.unit}/({req.model.param_units[name]})",
                "estimate": estimate,
                "analytic": exact,
                "abs_error": abs(estimate - exact),
                "rel_error": abs(estimate - exact) / abs(exact) if exact else None,
                "within": within(estimate, exact, *req.agree),
                "sigma_ratio": run.sigma[i] / run.mu_star[i] if run.mu_star[i] else 0.0,
            }
        )
    return rows


def _judge(req: MorrisRequest, gradient, table: list[dict], evidence: dict) -> CheckResult:
    value = _worst(table)
    spread = [r["param"] for r in table if r["sigma_ratio"] > req.max_sigma_ratio]
    if spread:
        reason = f"box too wide for a derivative comparison (spread effects: {spread})"
        return CheckResult(value, "1", Status.INDETERMINATE, evidence, reason)
    try:
        tight = _run(req, req.settings.tightened())
    except ModelRunError as exc:
        reason = f"tightened run failed: {exc}"
        return CheckResult(value, "1", Status.INDETERMINATE, evidence, reason)
    tight_table = compare(req, tight, gradient)
    evidence["comparison_tightened"] = tight_table
    evidence["reference"] = {
        "kind": "analytic_gradient",
        "model": req.model.name,
        "output": req.output.name,
        "at": req.nominal,
        "gradient": dict(gradient),
    }
    status, reason = stability(
        all(r["within"] for r in table), all(r["within"] for r in tight_table)
    )
    return CheckResult(value, "1", status, evidence, f"Morris effects {reason}")


def _worst(table: list[dict]) -> float | None:
    rel = [r["rel_error"] for r in table if r["rel_error"] is not None]
    return max(rel) if rel else None
