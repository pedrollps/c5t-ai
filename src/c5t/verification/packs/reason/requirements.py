"""reason.requirements: can all the locked requirements hold at once (and with the design)?

Each requirement is a formula over declared variables. Z3 is asked whether one assignment
satisfies them all. If not, the check is FAIL and names the smallest set it found that can't
hold together (Z3's unsat core, minimized), with each requirement's own words. Design values,
when given, are added as facts, so a core that includes one says which requirement the
design breaks. If asked, it also reports the best value a variable can reach under the other
requirements (for example the soonest possible re-engage), found by bisection with Z3, to
0.001% of the range. Z3 giving up (time limit, or 'unknown') is INDETERMINATE.

Units are labels here: the sense pack checks that formulas' units fit.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from c5t.core.locked import mismatch, sha256_file

from .expr import FormulaError, to_z3
from .result import CheckResult, Status, ToolMissingError

TIMEOUT_MS = 20_000


def _z3() -> Any:
    try:
        import z3
    except ImportError as exc:
        raise ToolMissingError("z3-solver is not installed (pip install c5t[reason])") from exc
    return z3


def load(path: Path) -> tuple[dict[str, dict], list[dict]]:
    data = tomllib.loads(path.read_text("utf-8"))
    variables, reqs = data.get("vars", {}), data.get("req", [])
    if not variables or not reqs:
        raise FormulaError(f"{path.name}: needs [vars.*] and [[req]] entries")
    ids = [r.get("id") for r in reqs]
    if None in ids or len(set(ids)) != len(ids):
        raise FormulaError(f"{path.name}: every [[req]] needs its own id")
    return variables, reqs


def declare(variables: dict[str, dict], z3: Any) -> dict[str, Any]:
    makers = {"real": z3.Real, "int": z3.Int, "bool": z3.Bool}
    out = {}
    for name, spec in variables.items():
        kind = spec.get("type", "real")
        if kind not in makers:
            raise FormulaError(f"var {name}: type must be real, int or bool")
        out[name] = makers[kind](name)
    return out


def solver(z3: Any, names: dict[str, Any], reqs: list[dict], design: dict[str, float]) -> Any:
    s = z3.Solver()
    s.set("timeout", TIMEOUT_MS)
    s.set("core.minimize", True)
    for req in reqs:
        s.assert_and_track(to_z3(req["formula"], names, z3), req["id"])
    for name, value in design.items():
        if name not in names:
            raise FormulaError(f"design value for unknown var {name!r}")
        s.assert_and_track(names[name] == z3.RealVal(str(value)), f"design:{name}")
    return s


def check_requirements(data: dict, base: Path) -> CheckResult:
    path = base / data["requirements"]
    evidence: dict[str, Any] = {"requirements": data["requirements"]}
    problem = mismatch(path, data.get("requirements_sha256", ""))
    if problem:
        return CheckResult(None, "", Status.FAIL, evidence, problem)
    try:
        z3 = _z3()
    except ToolMissingError as exc:
        return CheckResult(None, "", Status.SKIPPED, evidence | {"skip": "tool_missing"}, str(exc))
    variables, reqs = load(path)
    design = _design(base, data)
    names = declare(variables, z3)
    s = solver(z3, names, reqs, design)
    evidence |= {"requirements_sha256": sha256_file(path), "design": design}
    answer = s.check()
    bound = _bound(z3, names, variables, reqs, design, data.get("bound"))
    if bound:
        evidence["bound"] = bound
    if answer == z3.unknown:
        why = s.reason_unknown()
        return CheckResult(None, "", Status.INDETERMINATE, evidence, f"Z3 could not decide: {why}")
    if answer == z3.unsat:
        return _conflict(s, reqs, evidence)
    return _holds(s, data, reqs, design, bound, evidence)


def _conflict(s: Any, reqs: list[dict], evidence: dict[str, Any]) -> CheckResult:
    texts = {r["id"]: r.get("text", r["formula"]) for r in reqs}
    core = sorted(str(c) for c in s.unsat_core())
    evidence["conflict"] = [{"id": c, "text": texts.get(c, "design value")} for c in core]
    return CheckResult(None, "", Status.FAIL, evidence, f"these can't all hold: {', '.join(core)}")


def _holds(
    s: Any, data: dict, reqs: list[dict], design: dict, bound: dict | None, evidence: dict[str, Any]
) -> CheckResult:
    evidence["reference"] = data.get("reference") or f"locked {data['requirements']}"
    model = s.model()
    evidence["witness"] = {str(d): str(model[d]) for d in model.decls()}
    reason = f"all {len(reqs)} requirements can hold together" + (
        " with the design" if design else ""
    )
    if bound:
        return CheckResult(bound["value"], bound["unit"], Status.PASS, evidence, reason)
    return CheckResult(None, "", Status.PASS, evidence, reason)


def _design(base: Path, data: dict) -> dict[str, float]:
    if not data.get("design"):
        return {}
    return {
        k: float(v)
        for k, v in tomllib.loads((base / data["design"]).read_text("utf-8"))
        .get("design", {})
        .items()
    }


def _bound(
    z3: Any, names: dict, variables: dict, reqs: list[dict], design: dict, ask: dict | None
) -> dict[str, Any] | None:
    """The smallest (or largest) value ask['var'] can take with ask['relax'] left out."""
    if not ask:
        return None
    var, relax = ask["var"], set(ask.get("relax", []))
    kept = [r for r in reqs if r["id"] not in relax]
    spec = variables[var]
    lo, hi = float(spec["min"]), float(spec["max"])
    s = solver(z3, names, kept, design)
    if s.check() != z3.sat:
        return {
            "var": var,
            "unit": spec.get("unit", ""),
            "value": None,
            "relaxed": sorted(relax),
            "note": "no value: the other requirements can't hold either",
        }
    best = _bisect(z3, s, names[var], lo, hi, ask.get("sense", "min"))
    return {
        "var": var,
        "unit": spec.get("unit", ""),
        "value": best,
        "relaxed": sorted(relax),
        "sense": ask.get("sense", "min"),
    }


def _bisect(z3: Any, s: Any, x: Any, lo: float, hi: float, sense: str) -> float | None:
    """Narrow [lo, hi] to where the best reachable value of x lies (to 0.001% of the range)."""
    step = (hi - lo) * 1e-5
    while hi - lo > step:
        mid = (lo + hi) / 2
        s.push()
        s.add(x <= mid if sense == "min" else x >= mid)
        ok = s.check() == z3.sat
        s.pop()
        if (ok and sense == "min") or (not ok and sense != "min"):
            hi = mid
        else:
            lo = mid
    return round(hi if sense == "min" else lo, 4)
