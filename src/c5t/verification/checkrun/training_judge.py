"""Run the locked residual and conservation checks against the exact selected model."""

import hashlib
import json
import shutil
from pathlib import Path

from c5t.verification.packs.data.checks import check_residual
from c5t.verification.packs.model.conservation import instrument
from c5t.verification.packs.model.energy import check_energy


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def residual(train, policy, task, free_run, time, y):
    unit = policy["unit"]
    tol = float(policy["tol"])
    shutil.copyfile(train, "measured.csv")
    Path("criteria.toml").write_text(
        '[data]\nprovenance="MEASURED"\n[[residual]]\nsignal="y"\nmodel_output="y"\n'
        f"unit={json.dumps(unit)}\nrms_tol={tol}\nmax_abs_tol={10 * tol}\n",
        "utf-8",
    )
    sim = {"time": time.tolist(), "series": {"y": y.tolist()}, "units": {"y": unit}}
    Path("sim.json").write_text(json.dumps(sim, allow_nan=False), "utf-8")
    shape = {
        "inputs": ["u"],
        "free_run": free_run,
        "task": task,
        "resonance_hz": policy.get("resonance_hz"),
    }
    req = {
        "criteria": "criteria.toml",
        "structure": shape,
        "data": {"format": "csv", "csv": "measured.csv", "units": {"u": "1", "y": unit}},
        "model": {"kind": "sim_result", "file": "sim.json"},
        "locks": {n: "sha256:" + digest(Path(n)) for n in ("criteria.toml", "measured.csv")},
    }
    result = check_residual(req, Path.cwd()).to_dict()
    for row in result.get("evidence", {}).get("signals", {}).values():
        row.pop("series", None)
    return result


def conservation(model, energy, stop, n, *, integrated=False):
    path = Path("judged.mo").resolve()
    source = model + "\n" + energy["wrapper"]
    outputs = dict(energy["outputs"])
    if integrated:
        # Sample power between measurements. Keep the independent 4x refinement.
        n = 8 * (n - 1) + 1
        source = instrument(source, energy["terms"])
        outputs.update(workIn="J", workOut="J")
    path.write_text(source, "utf-8")
    terms = energy["terms"]
    if any(not terms.get(k) for k in ("in", "out", "stored")):
        raise ValueError("incomplete balance")
    req = {
        "path": "modelica",
        "model": "C5tWorkAudit" if integrated else "EnergyCheck",
        "integrated_work": integrated,
        "rel_tol": 0.001,
        "terms": terms,
        "solver": {"t_end": stop, "n_points": n, "rtol": 1e-6},
        "modelica_file": {"file": str(path), "sha256": digest(path), "outputs": outputs},
    }
    receipt = check_energy(req).to_dict()
    if "initialization" in energy:
        receipt["initialization"] = energy["initialization"]
    return receipt
