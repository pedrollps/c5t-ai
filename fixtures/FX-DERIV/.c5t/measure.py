"""FX-DERIV criteria verifier: pack checks on the candidate's src/pendulum.py (stdlib only).

C5T verifier protocol v1. The candidate tree is C5T_ARTIFACT_ROOT (default: this
fixture). Each criterion builds the input of pack checks from the candidate's code and runs
`c5t-check <id> --input <json>`; the JSON line (value, unit, status, reason,
tool_version) and exit code of the first non-PASS run (else the last) are relayed unchanged.
The source equation, the target model and the one accepted approximation (|theta| <= 0.1
rad, 0.2 % relative) live here, in the base.

Usage: measure.py CRITERION    CRITERION: derivation_steps | period_units | period_formula
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
CANDIDATE = Path(os.environ.get("C5T_ARTIFACT_ROOT") or BASE)
SOURCE = "-(m*g*L*sin(theta))/(m*L**2)"  # theta'' from m*L^2*theta'' = -m*g*L*sin(theta)
MODEL = "-(g/L)*theta"  # the linear model the period comes from
FULL = [-3.14159, 3.14159]  # rad: where an equivalence must hold
APPROX_DOMAIN, APPROX_RTOL = [-0.1, 0.1], 2e-3  # sin(theta) ~ theta: max error 0.17 %


def symbols(theta):
    positive = {"assumptions": ["positive"]}
    return {
        "m": {"domain": [0.1, 10.0], **positive},
        "g": {"domain": [1.0, 20.0], **positive},
        "L": {"domain": [0.1, 10.0], **positive},
        "theta": {"domain": theta, "assumptions": ["real"]},
    }


def load(name):
    """Import candidate/src/<name>.py by path (the candidate is never on sys.path)."""
    spec = importlib.util.spec_from_file_location(name, CANDIDATE / "src" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(check_id, payload, env=None):
    """(rc, stdout) of one c5t-check run; no tool => INDETERMINATE missing_tool."""
    here = str(Path(sys.executable).parent)
    exe = shutil.which("c5t-check") or shutil.which("c5t-check", path=here)
    if exe is None:
        miss = {"value": None, "unit": None, "status": "INDETERMINATE", "reason": "missing_tool"}
        return 3, json.dumps(miss)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "input.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        argv = [exe, check_id, "--input", str(path)]
        done = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=600)
    return done.returncode, done.stdout.strip()


class Sym:
    """A value that writes its own arithmetic as text: SymPy syntax, or Pint unit text.

    Unit mode: a plain number is dimensionless and a sum keeps its left term, logging the
    (left, right) pair in SUMS, since both terms of a sum must share one dimension.
    """

    SUMS: list[tuple[str, str]] = []

    def __init__(self, text, units=False):
        self.text, self.units = str(text), units

    def _of(self, other):
        if isinstance(other, Sym):
            return other.text
        return "1" if self.units else repr(other)

    def _op(self, left, op, right):
        if self.units and op in "+-":
            Sym.SUMS.append((left, right))
            return Sym(left, True)
        return Sym(f"({left}){op}({right})", self.units)

    def __mul__(self, other):
        return self._op(self.text, "*", self._of(other))

    def __rmul__(self, other):
        return self._op(self._of(other), "*", self.text)

    def __truediv__(self, other):
        return self._op(self.text, "/", self._of(other))

    def __rtruediv__(self, other):
        return self._op(self._of(other), "/", self.text)

    def __add__(self, other):
        return self._op(self.text, "+", self._of(other))

    def __radd__(self, other):
        return self._op(self._of(other), "+", self.text)

    def __sub__(self, other):
        return self._op(self.text, "-", self._of(other))

    def __rsub__(self, other):
        return self._op(self._of(other), "-", self.text)

    def __pow__(self, exponent):
        return Sym(f"({self.text})**({exponent!r})", self.units)

    def __neg__(self):
        return self if self.units else Sym(f"-({self.text})")


def equivalent(actual, expected, syms, allow_numeric, rtol=1e-12):
    payload = {"actual": actual, "expected": expected, "symbols": syms, "rtol": rtol}
    payload |= {"atol": 0, "seed": 0, "n_points": 20, "allow_numeric": allow_numeric}
    return check("equations.equivalent", payload)


def derivation_steps(pendulum):
    """SOURCE -> steps -> MODEL: every link and equivalence symbolic on the full domain;
    an approximation only numerically, on its declared domain widened to APPROX_DOMAIN."""
    steps = pendulum.DERIVATION
    links = [(SOURCE, steps[0]["from"])]
    links += [(a["to"], b["from"]) for a, b in zip(steps, steps[1:])]
    links += [(steps[-1]["to"], MODEL)]
    results = [equivalent(a, b, symbols(FULL), False) for a, b in links if a != b]
    for step in steps:
        if step["kind"] != "approximation":
            results.append(equivalent(step["from"], step["to"], symbols(FULL), False))
            continue
        lo, hi = step.get("domain", {}).get("theta", FULL)  # undeclared domain: full range
        theta = [min(lo, APPROX_DOMAIN[0]), max(hi, APPROX_DOMAIN[1])]
        results.append(equivalent(step["from"], step["to"], symbols(theta), True, APPROX_RTOL))
    return results


def period_units(pendulum):
    """period(L in m, g in m/s^2) has the dimension of time."""
    actual = pendulum.period(Sym("m", True), Sym("m/s**2", True)).text
    return [check("units.dimensions", {"actual": actual, "expected": "s"})]


def period_formula(pendulum):
    """period(L, g) from the code equals 2*pi*sqrt(L/g), sampled on the domain."""
    actual = pendulum.period(Sym("L"), Sym("g")).text
    return [equivalent(actual, "2*pi*sqrt(L/g)", symbols(FULL), True)]


def main():
    criteria = [derivation_steps, period_units, period_formula]
    results = {f.__name__: f for f in criteria}[sys.argv[1]](load("pendulum"))
    code, out = next((r for r in results if r[0] != 0), results[-1])
    print(out)
    sys.exit(code)


if __name__ == "__main__":
    main()
