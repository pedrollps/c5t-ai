"""model.requirements: timed requirements as STL, judged with rtamt and read back directly."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import numpy as np

from c5t.verification.packs.model.outcome import input_error, result, run_error
from c5t.verification.packs.model.result import (
    CheckResult,
    ModelRunError,
    SimResult,
    Status,
    ToolMissingError,
)
from c5t.verification.packs.model.runner import Context, default_context, execute, parse_request

KINDS = ("always", "eventually")
OPS = ("<=", ">=")
STATES = ("LOCKED", "DRAFT")


@dataclass(frozen=True)
class Requirement:
    """'always[a,b](output op bound)' or 'eventually[...]', LOCKED by the owner or still DRAFT."""

    name: str
    output: str
    kind: str
    op: str
    bound: float
    window: tuple[float, float] | None
    state: str

    def text(self, t_end: float) -> str:
        """The rtamt spec, with the bound written out exactly."""
        a, b = self.window or (0.0, t_end)
        bound = format(Decimal(repr(self.bound)), "f")
        return f"out = {self.kind}[{a!r},{b!r}](x {self.op} {bound})"


def _window(raw):
    window = raw.get("window")
    if window is not None and (not isinstance(window, (list, tuple)) or len(window) != 2):
        raise ValueError("expected two window endpoints")
    return tuple(float(v) for v in window) if window is not None else None


def parse(raw: Mapping[str, Any]) -> Requirement:
    """One requirement from the input; ValueError on an unknown kind, operator or state."""
    window = _window(raw)
    req = Requirement(
        name=str(raw["name"]),
        output=str(raw["output"]),
        kind=str(raw.get("kind", "always")),
        op=str(raw["op"]),
        bound=float(raw["bound"]),
        window=window,
        state=str(raw.get("state", "DRAFT")).upper(),
    )
    if req.kind not in KINDS or req.op not in OPS or req.state not in STATES:
        raise ValueError(f"{req.name}: kind in {KINDS}, op in {OPS}, state in {STATES}")
    if not np.isfinite(req.bound):
        raise ValueError("expected a finite bound")
    if req.window and not 0 <= req.window[0] <= req.window[1] < np.inf:
        raise ValueError("invalid requirement window")
    return req


def rtamt_robustness(req: Requirement, time: np.ndarray, values: np.ndarray) -> float:
    """Robustness at t = 0 from rtamt's dense-time evaluator."""
    try:
        import rtamt  # noqa: PLC0415 (optional; runs on Python 3.12 or older)
    except ImportError as exc:
        raise ToolMissingError("rtamt is not installed (it needs Python <= 3.12)") from exc
    spec = rtamt.StlDenseTimeSpecification()
    spec.declare_var("x", "float")
    spec.declare_var("out", "float")
    spec.spec = req.text(float(time[-1]))
    spec.parse()
    out = spec.evaluate(["x", [[float(t), float(v)] for t, v in zip(time, values, strict=True)]])
    return float(out[0][1])


def direct(req: Requirement, time: np.ndarray, values: np.ndarray) -> tuple[float, float]:
    """(robustness, time of the worst point) read from the samples, linear between them."""
    a, b = req.window or (0.0, float(time[-1]))
    if not time.size or not time[0] <= a <= b <= time[-1]:
        raise ValueError("requirement window outside simulation")
    inside = (time > a) & (time < b)
    t = np.concatenate(([a], time[inside], [b]))
    x = np.concatenate(([np.interp(a, time, values)], values[inside], [np.interp(b, time, values)]))
    margin = req.bound - x if req.op == "<=" else x - req.bound
    k = int(np.argmin(margin) if req.kind == "always" else np.argmax(margin))
    return float(margin[k]), float(t[k])


def measure(req: Requirement, run: SimResult) -> dict[str, Any]:
    """Robustness by rtamt and by direct reading, and whether the two agree."""
    values = run.output(req.output)
    by_hand, at = direct(req, run.time, values)
    by_tool = rtamt_robustness(req, run.time, values)
    scale = 1.0 + abs(req.bound) + float(np.max(np.abs(values)))
    return {
        "name": req.name,
        "state": req.state,
        "stl": req.text(float(run.time[-1])),
        "robustness": by_tool,
        "direct": by_hand,
        "worst_at": at,
        "agree": abs(by_tool - by_hand) <= 1e-9 * scale,
        "holds": by_tool >= 0,
    }


def check_requirements(data: Mapping[str, Any], ctx: Context | None = None) -> CheckResult:
    """LOCKED requirements decide; DRAFT ones are measured only (the plan's stage 8 rule)."""
    ctx = ctx or default_context()
    try:
        req = parse_request(data)
        reqs = [parse(r) for r in data["requirements"]]
        first_run = execute(req, req.settings, ctx)
        tight_run = execute(req, req.settings.tightened(), ctx)
        first = [measure(r, first_run) for r in reqs]
        tight = [measure(r, tight_run) for r in reqs]
    except (KeyError, ValueError, TypeError) as exc:
        return input_error(exc)
    except (ToolMissingError, ModelRunError) as exc:
        return run_error(exc, bool(data.get("optional", False)))
    return _judge(first, tight)


def _judge(first: list[dict], tight: list[dict]) -> CheckResult:
    worst = min((a["robustness"] for a in first if a["state"] == "LOCKED"), default=None)
    evidence: dict[str, Any] = {"requirements": first, "tightened": tight}
    status, reason = _verdict(first, tight)
    if status in (Status.PASS, Status.FAIL) or "tightened" in reason:
        evidence["reference"] = "LOCKED requirements (criteria), robustness by rtamt"
    return result(worst, "", status, evidence, reason)


def _verdict(first: list[dict], tight: list[dict]) -> tuple[Status, str]:
    pairs = list(zip(first, tight, strict=True))
    locked = [(a, b) for a, b in pairs if a["state"] == "LOCKED"]
    if why := _not_judged(locked):
        return Status.INDETERMINATE, why
    broken = [a for a, _ in locked if not a["holds"]]
    if not broken:
        return Status.PASS, "every LOCKED requirement holds"
    names = ", ".join(
        f"{a['name']} (worst {a['robustness']:.4g} at t = {a['worst_at']:.4g})" for a in broken
    )
    return Status.FAIL, f"requirement violated: {names}"


def _not_judged(locked: list[tuple[dict, dict]]) -> str:
    """Why no PASS or FAIL can be given, or '' when one can."""
    if not all(a["agree"] and b["agree"] for a, b in locked):
        return "rtamt and the direct reading disagree"
    if not locked:
        return "only DRAFT requirements: measured, not judged"
    if any(a["holds"] != b["holds"] for a, b in locked):
        return "a requirement changed verdict when the solver was tightened"
    return ""
