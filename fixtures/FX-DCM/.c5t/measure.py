"""FX-DCM criteria verifier: pack checks on the candidate's src/dcm.py (stdlib only).

C5T verifier protocol v1. The candidate tree is C5T_ARTIFACT_ROOT (default: this
fixture). Each criterion builds the input of pack checks from the candidate's code and runs
`c5t-check <id> --input <json>`; the JSON line (value, unit, status, reason,
tool_version) and exit code of the first non-PASS run (else the last) are relayed unchanged.
State, input and their units are fixed here, in the base; parameter values and their
declared units come from the candidate.

Usage: measure.py CRITERION    CRITERION: ode_units | power_balance | torque_line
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
STATE_UNITS = {"i": "A", "w": "rad/s", "v": "V"}
STATE = {"i": 2.0, "w": 50.0, "v": 12.0}  # A, rad/s, V: an arbitrary operating point
POSITIVE = {"domain": [0.01, 10.0], "assumptions": ["positive"]}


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


def ode_units(dcm):
    """Every sum in derivatives() is dimension-consistent and di/dt, dw/dt come out right."""
    p = {name: Sym(unit, True) for name, unit in dcm.UNITS.items()}
    x = {name: Sym(unit, True) for name, unit in STATE_UNITS.items()}
    di, dw = dcm.derivatives(x["i"], x["w"], x["v"], p)
    pairs = [*Sym.SUMS, (di.text, "A/s"), (dw.text, "rad/s**2")]
    return [check("units.dimensions", {"actual": a, "expected": e}) for a, e in pairs]


def power_balance(dcm):
    """V*i = R*i^2 + b*w^2 + d/dt(L*i^2/2 + J*w^2/2) at STATE with the candidate's numbers."""
    p, (i, w, v) = dcm.PARAMS, STATE.values()
    di, dw = dcm.derivatives(i, w, v, p)
    payload = {
        "power_in": v * i,
        "power_out": p["R"] * i**2 + p["b"] * w**2,
        "d_energy_dt": p["L"] * i * di + p["J"] * w * dw,
        "rtol": 1e-9,
        "atol": 0,
        "unit": "W",
    }
    return [check("energy.power_balance", payload)]


def torque_line(dcm):
    """T_stall*(1 - w/w0) from the code is kt*(V - ke*w)/R, proven symbolically."""
    names = [*dcm.PARAMS, "w", "V"]
    p = {name: Sym(name) for name in dcm.PARAMS}
    actual = dcm.torque_at(Sym("w"), Sym("V"), p).text
    payload = {
        "actual": actual,
        "expected": "kt*(V - ke*w)/R",
        "symbols": {name: POSITIVE for name in names},
        "rtol": 1e-12,
        "atol": 0,
        "seed": 0,
        "n_points": 20,
        "allow_numeric": False,
    }
    return [check("equations.equivalent", payload)]


def main():
    criteria = {"ode_units": ode_units, "power_balance": power_balance, "torque_line": torque_line}
    results = criteria[sys.argv[1]](load("dcm"))
    code, out = next((r for r in results if r[0] != 0), results[-1])
    print(out)
    sys.exit(code)


if __name__ == "__main__":
    main()
