"""FX-2ND criteria verifier: pack checks on the candidate's src/pi_design.py (stdlib only).

C5T verifier protocol v1. The candidate tree is C5T_ARTIFACT_ROOT (default: this
fixture). Each criterion builds the input of one pack check from the candidate's code and
runs `c5t-check <id> --input <json>`; its JSON line (value, unit, status, reason,
tool_version) and exit code are relayed unchanged. The plant (b = 2) and the closed-loop
simulation live here; the overshoot requirement comes from criteria.toml (argv).

Usage: measure.py pi_coefficients | measure.py overshoot OS_MAX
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
PLANT_B = 2.0  # P(s) = b/s: ENUNCIADO.md
DT, T_END = 1e-3, 2.0  # s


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


def pi_coefficients(design):
    """s^2 + b*Kp*s + b*Ki with the code's gains is s^2 + 2*zeta*wn*s + wn^2, symbolically."""
    kp, ki = design.pi_gains(Sym("zeta"), Sym("wn"), Sym("b"))
    actual = f"s**2 + b*({kp.text})*s + b*({ki.text})"
    payload = {
        "actual": actual,
        "expected": "s**2 + 2*zeta*wn*s + wn**2",
        "symbols": {
            "s": {"domain": [-100.0, 100.0], "assumptions": ["real"]},
            "zeta": {"domain": [0.05, 2.0], "assumptions": ["positive"]},
            "wn": {"domain": [0.1, 100.0], "assumptions": ["positive"]},
            "b": {"domain": [0.1, 10.0], "assumptions": ["positive"]},
        },
        "rtol": 1e-12,
        "atol": 0,
        "seed": 0,
        "n_points": 20,
        "allow_numeric": False,
    }
    return check("equations.equivalent", payload)


def step_trace(kp, ki):
    """RK4 unit step of the loop on PLANT_B: z' = r - y, u = Ki*z - Kp*y, y' = b*u.

    That is the PI with set-point prefilter: Y/R = b*Ki / (s^2 + b*Kp*s + b*Ki).
    """

    def f(y, z):
        return PLANT_B * (ki * z - kp * y), 1.0 - y

    y = z = 0.0
    t, u, ys = [], [], []
    for k in range(round(T_END / DT) + 1):
        t.append(k * DT)
        u.append(ki * z - kp * y)
        ys.append(y)
        a1, b1 = f(y, z)
        a2, b2 = f(y + DT / 2 * a1, z + DT / 2 * b1)
        a3, b3 = f(y + DT / 2 * a2, z + DT / 2 * b2)
        a4, b4 = f(y + DT * a3, z + DT * b3)
        y, z = y + DT / 6 * (a1 + 2 * a2 + 2 * a3 + a4), z + DT / 6 * (b1 + 2 * b2 + 2 * b3 + b4)
    return {"t": t, "u": u, "y": ys}


def overshoot(design, os_max):
    """The code's design (zeta, wn, gains) on the real plant meets overshoot <= os_max."""
    kp, ki = design.pi_gains(design.ZETA, design.WN, design.B)
    spec = {"y0": 0.0, "r": 1.0, "os_max": os_max}
    return check("control.stl", {"trace": step_trace(kp, ki), "spec": spec, "tol": 0, "unit": "1"})


def main():
    design = load("pi_design")
    if sys.argv[1] == "pi_coefficients":
        code, out = pi_coefficients(design)
    else:
        code, out = overshoot(design, float(sys.argv[2]))
    print(out)
    sys.exit(code)


if __name__ == "__main__":
    main()
