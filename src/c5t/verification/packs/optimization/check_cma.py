"""``optimization.cma``: CMA-ES on a simulated objective, checked against the exact answer.

Order of the verdict:
1. a claim (optional) that disagrees with the exact answer: FAIL;
2. no exact answer for the problem: INDETERMINATE (a search alone is not PASS);
3. CMA-ES did not reach the residual tolerance: INDETERMINATE;
4. CMA-ES answer vs exact answer, at the requested and at tightened solver
   settings: both agree PASS, both differ FAIL, verdict changes INDETERMINATE.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from c5t.verification.packs.optimization.cma_search import CmaOptions, CmaRun, run_cma
from c5t.verification.packs.optimization.problems import PROBLEMS, Problem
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
class CmaRequest:
    problem: Problem
    params: dict[str, float]
    settings: SolverSettings
    opts: CmaOptions
    agree: tuple[float, float]
    claim: list[float] | None
    claim_tol: tuple[float, float]


def parse(data: Mapping[str, Any], problems: Mapping[str, Problem]) -> CmaRequest:
    name = str(data.get("problem", "zeta_for_overshoot"))
    if name not in problems:
        raise ValueError(f"unknown problem {name!r}; known: {sorted(problems)}")
    problem = problems[name]
    claim_data = dict(data.get("claim") or {})
    claim = claim_data.pop("value", None)
    if claim is not None:
        claim = [float(v) for v in (claim if isinstance(claim, list) else [claim])]
        if len(claim) != len(problem.variables):
            raise ValueError(f"claim.value needs {len(problem.variables)} values")
    return CmaRequest(
        problem=problem,
        params=merge_params(problem.defaults, data.get("params")),
        settings=SolverSettings.from_dict(data.get("solver")),
        opts=CmaOptions.from_dict(data.get("cma")),
        agree=tolerance(data.get("agree"), 1e-5, 0.0),
        claim=claim,
        claim_tol=tolerance(claim_data, 5e-4, 0.0),
    )


def check_cma(
    data: Mapping[str, Any], problems: Mapping[str, Problem] | None = None
) -> CheckResult:
    optional = bool(data.get("optional", False))
    evidence: dict[str, Any] = {"input_hash": input_hash(data), "determinism": determinism()}
    try:
        req = parse(data, problems or PROBLEMS)
        evidence |= _request_evidence(req)
        evidence["tools"] = [tool("cma"), tool("scipy")]
        exact = req.problem.exact(req.params) if req.problem.exact else None
        evidence["exact"] = exact
        early = _claim_verdict(req, exact, evidence)
        if early is not None:
            return early
        first = run_cma(req.problem, req.params, req.settings, req.opts)
    except (KeyError, ValueError, TypeError) as exc:
        return input_error(exc, evidence)
    except ToolMissingError as exc:
        return tool_missing(exc, optional, evidence)
    except ModelRunError as exc:
        return _result(req, None, Status.INDETERMINATE, evidence, f"simulation failed: {exc}")
    evidence["cma"] = first.to_dict()
    return _judge(req, exact, first, evidence)


def _request_evidence(req: CmaRequest) -> dict[str, Any]:
    p = req.problem
    return {
        "problem": {"name": p.name, "variables": list(p.variables), "units": list(p.units)},
        "params": req.params,
        "param_units": {k: p.param_units[k] for k in req.params},
        "solver": req.settings.to_dict(),
        "cma_options": {
            "seed": req.opts.seed,
            "x0": list(req.opts.x0 or p.x0),
            "sigma0": req.opts.sigma0 if req.opts.sigma0 is not None else p.sigma0,
            "bounds": [list(p.lower), list(p.upper)],
            "max_evals": req.opts.max_evals,
            "residual_tol": req.opts.residual_tol,
        },
        "agree": {"abs_tol": req.agree[0], "rel_tol": req.agree[1]},
    }


def _claim_verdict(req: CmaRequest, exact: list[float] | None, evidence: dict[str, Any]):
    if req.claim is not None:
        evidence["claim"] = {
            "value": req.claim,
            "abs_tol": req.claim_tol[0],
            "rel_tol": req.claim_tol[1],
        }
    if exact is None:
        return _result(
            req, None, Status.INDETERMINATE, evidence, "no exact answer to check against"
        )
    if req.claim is not None and not _all_within(req.claim, exact, req.claim_tol):
        return _result(
            req, None, Status.FAIL, evidence, "the claim disagrees with the exact answer"
        )
    return None


def _judge(
    req: CmaRequest, exact: list[float], first: CmaRun, evidence: dict[str, Any]
) -> CheckResult:
    value = first.x[0] if len(first.x) == 1 else None
    if not first.converged:
        reason = "CMA-ES did not reach the residual tolerance"
        return _result(req, value, Status.INDETERMINATE, evidence, reason)
    try:
        tight = run_cma(req.problem, req.params, req.settings.tightened(), req.opts)
    except ModelRunError as exc:
        reason = f"tightened run failed: {exc}"
        return _result(req, value, Status.INDETERMINATE, evidence, reason)
    evidence["cma_tightened"] = tight.to_dict()
    if not tight.converged:
        reason = "CMA-ES did not converge at the tightened settings"
        return _result(req, value, Status.INDETERMINATE, evidence, reason)
    evidence["error"] = [x - e for x, e in zip(first.x, exact, strict=True)]
    evidence["reference"] = {
        "kind": "closed_form",
        "problem": req.problem.name,
        "params": req.params,
        "exact": exact,
    }
    status, reason = stability(
        _all_within(first.x, exact, req.agree), _all_within(tight.x, exact, req.agree)
    )
    return _result(req, value, status, evidence, f"CMA-ES answer {reason}")


def _all_within(values: list[float], targets: list[float], tol: tuple[float, float]) -> bool:
    return all(within(v, t, *tol) for v, t in zip(values, targets, strict=True))


def _result(
    req: CmaRequest, value: float | None, status: Status, evidence: dict[str, Any], reason: str
) -> CheckResult:
    unit = req.problem.units[0] if len(req.problem.units) == 1 else ""
    return CheckResult(value, unit, status, evidence, reason)
