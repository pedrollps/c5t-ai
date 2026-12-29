"""model.energy_balance: energy in = energy out + energy stored, within Base B's tolerance."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import numpy as np

from c5t.verification.packs.model.checks import decide, summary
from c5t.verification.packs.model.conservation import crosscheck
from c5t.verification.packs.model.outcome import input_error, result, run_error
from c5t.verification.packs.model.result import (
    CheckResult,
    ModelRunError,
    SimResult,
    Status,
    ToolMissingError,
)
from c5t.verification.packs.model.runner import Context, default_context, execute, parse_request


def integrate(time: np.ndarray, values: np.ndarray) -> float:
    """Trapezoid integral of a sampled power over time."""
    return float(np.sum((values[1:] + values[:-1]) * np.diff(time)) / 2.0)


def balance(run: SimResult, terms: Mapping[str, list[str]]) -> dict[str, float]:
    """Energy in, out and stored over the run, the residual and the relative residual."""
    e_in = sum(integrate(run.time, run.output(n)) for n in terms["in"])
    e_out = sum(integrate(run.time, run.output(n)) for n in terms["out"])
    stored = sum(float(run.output(n)[-1] - run.output(n)[0]) for n in terms["stored"])
    residual = e_in - e_out - stored
    return {
        "energy_in": e_in,
        "energy_out": e_out,
        "stored": stored,
        "residual": residual,
        "relative": abs(residual) / max(abs(e_in), 1e-300),
    }


def _finer(settings):
    """Tightened solver and a 4x finer output grid: the power is integrated on the grid, so a
    coarse grid hides energy at the input's jumps; a finer grid shows it (the verdict changes)."""
    tight = settings.tightened()
    return replace(tight, n_points=(settings.n_points - 1) * 4 + 1)


def _tolerance(data):
    tol = data.get("rel_tol")
    if tol is not None:
        if isinstance(tol, bool) or not np.isfinite(float(tol)) or float(tol) < 0:
            raise ValueError("expected a finite nonnegative relative tolerance")
        tol = float(tol)
    return tol


def _valid_names(names):
    return all(isinstance(n, str) and n.strip() for n in names) and len(set(names)) == len(names)


def _criteria(data):
    terms = {key: data["terms"][key] for key in ("in", "out", "stored")}
    if not terms["in"] or not all(isinstance(v, (list, tuple)) for v in terms.values()):
        raise ValueError("expected lists of energy terms with at least one input")
    names = [name for group in terms.values() for name in group]
    if not _valid_names(names):
        raise ValueError("energy terms must be distinct nonempty signal names")
    tol = _tolerance(data)
    return terms, tol


def check_energy(data: Mapping[str, Any], ctx: Context | None = None) -> CheckResult:
    """Balance at the requested and the tightened solver settings; no tolerance = no verdict."""
    if ctx is None and data.get("integrated_work") and data.get("path") == "modelica":
        from c5t.verification.packs.model.modelica_path import default_session_factory
        from c5t.verification.packs.model.reuse import FitCache

        with FitCache(default_session_factory, runtime=frozenset(), capacity=1) as cache:
            return check_energy(data, replace(default_context(), fit_cache=cache))
    return _check_grids(data, ctx or default_context())


def _check_grids(data, ctx):
    try:
        req = parse_request(data)
        terms, tol = _criteria(data)
        first = execute(req, req.settings, ctx)
        got = balance(first, terms)
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        return input_error(exc)
    except (ToolMissingError, ModelRunError) as exc:
        return run_error(exc, bool(data.get("optional", False)))
    evidence: dict[str, Any] = {
        "terms": terms,
        "balance": got,
        "run": summary(first, terms["in"][0]),
    }
    if tol is None:
        return result(
            got["relative"],
            "1",
            Status.INDETERMINATE,
            evidence,
            "no tolerance locked in Base B: the balance is evidence only",
        )
    try:
        refined = execute(req, _finer(req.settings), ctx)
        tight = balance(refined, terms)
    except (ToolMissingError, ModelRunError) as exc:
        return result(
            got["relative"], "1", Status.INDETERMINATE, evidence, f"tightened run failed: {exc}"
        )
    evidence |= {
        "tightened_balance": tight,
        "reference": f"energy in = out + stored, relative residual <= {tol}",
    }
    status, _ = decide(got["relative"] <= float(tol), tight["relative"] <= float(tol))
    return _verdict(data, terms, first, refined, evidence, status, tol)


def _verdict(data, terms, first, refined, evidence, status, tol):
    got = evidence["balance"]
    if data.get("integrated_work"):
        try:
            checks = [crosscheck(run, terms) for run in (first, refined)]
        except (ValueError, KeyError, ModelRunError) as exc:
            return input_error(exc)
        evidence["work_checks"] = checks
        if not all(row["consistent"] for row in checks):
            return result(
                got["relative"],
                "1",
                Status.FAIL,
                evidence,
                "integrated work and quadrature must agree within 0.1% on both grids",
            )
    reason = {
        Status.PASS: "energy balances within the tolerance at requested and tightened settings",
        Status.FAIL: f"energy does not balance: relative residual {got['relative']:.3g} > {tol}",
    }.get(
        status,
        "verdict changed with a tighter solver and a 4x finer grid: the grid is too coarse for "
        "the input's jumps; ask again with more n_points",
    )
    return result(got["relative"], "1", status, evidence, reason)
