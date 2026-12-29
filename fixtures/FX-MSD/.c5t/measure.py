"""FX-MSD criteria verifier: pack checks on the candidate's src/msd.py (stdlib only).

C5T verifier protocol v1. The candidate tree is C5T_ARTIFACT_ROOT (default: this
fixture). Each criterion runs the candidate's integrator, builds the input of one pack check
and runs `c5t-check <id> --input <json>`; its JSON line (value, unit, status, reason,
tool_version) and exit code are relayed unchanged. The physical values (m, k, c), the exact
solution and the declared environment live here, in the base.

Usage: measure.py CRITERION    CRITERION: rk4_order | energy_conserved | energy_damped | sim_bitwise
"""

import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
CANDIDATE = Path(os.environ.get("C5T_ARTIFACT_ROOT") or BASE)
M, K, C = 1.0, 100.0, 2.0  # kg, N/m, N*s/m: ENUNCIADO.md
DECLARED = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PYTHONHASHSEED": "0"}
SEEDS = (0, 1, 2)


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


def exact_free(t, x0=1.0):
    """Closed-form x(t) of the underdamped free response from (x0, 0) with M, K, C."""
    wn, zeta = math.sqrt(K / M), C / (2 * math.sqrt(K * M))
    wd = wn * math.sqrt(1 - zeta**2)
    return math.exp(-zeta * wn * t) * x0 * (math.cos(wd * t) + zeta * wn / wd * math.sin(wd * t))


def energy(x, v):
    return 0.5 * M * v**2 + 0.5 * K * x**2


def rk4_order(msd):
    """Max error against the exact solution on a 10 ms grid over 1 s, at dt, dt/2, dt/4."""
    steps, errors = [0.01, 0.005, 0.0025], []
    for dt in steps:
        n, every = round(1.0 / dt), round(0.01 / dt)
        xs, _ = msd.simulate(1.0, 0.0, dt, n, m=M, c=C, k=K)
        errors.append(max(abs(xs[j] - exact_free(j * dt)) for j in range(0, n + 1, every)))
    payload = {"steps": steps, "errors": errors, "validity_domain": [1e-4, 0.02]}
    payload |= {"regime": "smooth", "expected_order": 4, "rtol": 0, "atol": 0.3}
    return check("numerics.convergence", payload)


def energy_conserved(msd):
    """c = 0: energy after 10 s of 1 ms RK4 steps equals the initial energy."""
    xs, vs = msd.simulate(1.0, 0.0, 1e-3, 10_000, m=M, c=0.0, k=K)
    payload = {"initial": energy(xs[0], vs[0]), "energy_in": 0, "energy_out": 0}
    payload |= {"final": energy(xs[-1], vs[-1]), "rtol": 1e-6, "atol": 0, "unit": "J"}
    return check("energy.balance", payload)


def energy_damped(msd):
    """c = 2: initial energy = final energy + dissipated c*v^2 (Simpson over 3 s of 1 ms)."""
    dt, n = 1e-3, 3000
    xs, vs = msd.simulate(1.0, 0.0, dt, n, m=M, c=C, k=K)
    p = [C * v**2 for v in vs]
    lost = dt / 3 * (p[0] + p[-1] + 4 * math.fsum(p[1:-1:2]) + 2 * math.fsum(p[2:-1:2]))
    payload = {"initial": energy(xs[0], vs[0]), "energy_in": 0, "energy_out": lost}
    payload |= {"final": energy(xs[-1], vs[-1]), "rtol": 1e-6, "atol": 0, "unit": "J"}
    return check("energy.balance", payload)


def sim_bitwise(msd):
    """Each seed's run, done twice in fresh processes under DECLARED, is bit-for-bit equal."""
    env = {**os.environ, **DECLARED}
    runs = [[], []]
    for seed in SEEDS:
        for run in runs:
            argv = [sys.executable, __file__, "seeded", str(seed)]
            done = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)
            run.extend(json.loads(done.stdout))
    payload = {"first": runs[0], "second": runs[1], "declared_environment": DECLARED}
    return check("numerics.bitwise", payload, env=env)


def main():
    msd = load("msd")
    if sys.argv[1] == "seeded":  # child of sim_bitwise: one seeded run as JSON
        print(json.dumps(msd.simulate_seeded(int(sys.argv[2]))))
        return
    criteria = [rk4_order, energy_conserved, energy_damped, sim_bitwise]
    code, out = {f.__name__: f for f in criteria}[sys.argv[1]](msd)
    print(out)
    sys.exit(code)


if __name__ == "__main__":
    main()
