"""FX-RC criteria verifier: pack checks on the candidate's src/rc.py (stdlib only).

C5T verifier protocol v1. The candidate tree is C5T_ARTIFACT_ROOT (default: this
fixture). Each criterion builds the input of one pack check from the candidate's code and
runs `c5t-check <id> --input <json>`; its JSON line (value, unit, status, reason,
tool_version) and exit code are relayed unchanged. Known values (R, C, t) live here, in
the base, never in the candidate.

Usage: measure.py CRITERION    CRITERION: tau_units | charge_exact | filter_exact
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
R, C, V_SOURCE, T = 10e3, 100e-6, 1.0, 1.0  # ohm, F, V, s: ENUNCIADO.md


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


def exact_rc(observed):
    """exact.rc: closed-form charge from 0 V to V_SOURCE at t = T, in V."""
    payload = {"resistance": R, "capacitance": C, "v_source": V_SOURCE, "v0": 0.0, "t": T}
    return check(
        "exact.rc", {**payload, "observed": observed, "rtol": 0, "atol": 1e-9, "unit": "V"}
    )


def main():
    rc = load("rc")
    criterion = sys.argv[1]
    if criterion == "tau_units":
        actual = rc.tau(Sym("ohm", True), Sym("F", True)).text
        code, out = check("units.dimensions", {"actual": actual, "expected": "s"})
    elif criterion == "charge_exact":
        code, out = exact_rc(rc.v_charge(T, R, C, V_SOURCE))
    elif criterion == "filter_exact":
        dt = 0.01  # s; 100 samples of a unit step reach t = T
        code, out = exact_rc(rc.lowpass([V_SOURCE] * 100, dt, rc.tau(R, C))[-1])
    else:
        raise SystemExit(f"unknown criterion {criterion!r}")
    print(out)
    sys.exit(code)


if __name__ == "__main__":
    main()
