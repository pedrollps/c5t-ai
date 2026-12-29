"""control.options: simulate every option of a decision and say which meet the locked requirements.

Each option (a damping ratio, or a gain) is simulated with python-control; a second, separate
method checks it (the closed-form overshoot for a second-order system, the DC-gain final value
for a unity-feedback loop), because a tool never grades its own work. If the two disagree the
answer is INDETERMINATE. The check never picks: it lists which options meet the requirements,
and the owner decides.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from c5t.core.locked import mismatch, sha256_file

from . import closed_form, simulate
from .result import CheckResult, Status, ToolMissingError

AGREE_PCT = 0.05  # overshoot: simulation and closed form within 0.05 percentage points
AGREE_FINAL = 1e-3
LIMITS = {
    "overshoot": "overshoot_pct",
    "settling_time": "settling_time_s",
    "rise_time": "rise_time_s",
}


def _second_check(plant: dict, option: float, m: dict) -> tuple[bool, dict]:
    if plant["kind"] == "second_order":
        want = closed_form.overshoot_pct(option)
        return abs(want - m["overshoot_pct"]) <= AGREE_PCT, {"closed_form_overshoot_pct": want}
    want = closed_form.unity_feedback_final(option, simulate.dc_gain(plant))
    return abs(want - m["final_value"]) <= AGREE_FINAL, {"closed_form_final_value": want}


def _misses(m: dict, reqs: dict) -> list[str]:
    out = []
    for name, req in reqs.items():
        value = m.get(LIMITS[name])
        if value is not None and value > float(req["max"]):
            out.append(f"{name} {value:.3g} > {req['max']}")
    return out


def _option(plant: dict, reqs: dict, value: float) -> dict:
    m = simulate.metrics(simulate.system(plant, value))
    row: dict = {"option": value, **m}
    if not m["stable"]:
        row.update(meets=False, misses=["unstable"], agree=True)
        return row
    agree, extra = _second_check(plant, value, m)
    misses = _misses(m, reqs)
    row.update(extra, agree=agree and m["finite"], misses=misses, meets=not misses)
    return row


def check_options(data: dict, base: Path) -> CheckResult:
    plant_path, req_path = base / data["plant"], base / data["requirements"]
    evidence: dict = {"plant": data["plant"], "requirements": data["requirements"]}
    for path, key in ((plant_path, "plant_sha256"), (req_path, "requirements_sha256")):
        if data.get(key) and mismatch(path, data[key]):
            return CheckResult(None, "", Status.FAIL, evidence, mismatch(path, data[key]))
    plant = tomllib.loads(plant_path.read_text("utf-8"))["plant"]
    reqs = tomllib.loads(req_path.read_text("utf-8"))["req"]
    unknown = sorted(set(reqs) - set(LIMITS))
    if unknown:
        return CheckResult(
            None, "", Status.INDETERMINATE, evidence, f"unknown requirement {unknown}"
        )
    try:
        rows = [_option(plant, reqs, float(v)) for v in data["options"]["values"]]
    except ToolMissingError as exc:
        return CheckResult(None, "", Status.SKIPPED, evidence, str(exc))
    evidence.update(
        option_name=data["options"]["name"],
        options=rows,
        plant_sha256=sha256_file(plant_path),
        requirements_sha256=sha256_file(req_path),
    )
    if data.get("series_out"):
        evidence["series"] = _write_series(plant, rows, data, base)
    return _verdict(rows, evidence, data)


def _write_series(plant: dict, rows: list[dict], data: dict, base: Path) -> str:
    """Each stable option's step response as one CSV column, for Rerun and Marimo."""
    stable = [r for r in rows if r["stable"]]
    end = 1.5 * max([r.get("settling_time_s", 1.0) for r in stable] + [1.0])
    name = data["options"]["name"]
    systems = {f"{name}={r['option']:g}": simulate.system(plant, r["option"]) for r in stable}
    table = simulate.step_series(systems, end)
    out = base / data["series_out"]
    out.parent.mkdir(parents=True, exist_ok=True)
    columns = list(table)
    lines = [",".join(columns)] + [
        ",".join(f"{table[c][i]:.6g}" for c in columns) for i in range(len(table["t"]))
    ]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return data["series_out"]


def _verdict(rows: list[dict], evidence: dict, data: dict) -> CheckResult:
    name = data["options"]["name"]
    disagree = [r["option"] for r in rows if not r["agree"]]
    meeting = [r["option"] for r in rows if r["meets"]]
    if disagree:
        why = f"simulation and second method disagree for {name} = {disagree}"
        return CheckResult(len(meeting), "options", Status.INDETERMINATE, evidence, why)
    if not meeting:
        why = "no option meets the requirements: " + "; ".join(
            f"{name} = {r['option']}: {', '.join(r['misses'])}" for r in rows
        )
        return CheckResult(0, "options", Status.FAIL, evidence, why)
    evidence["reference"] = data.get("reference") or data["requirements"]
    why = f"{name} = {meeting} meet the requirements ({len(rows)} simulated); the owner chooses"
    return CheckResult(len(meeting), "options", Status.PASS, evidence, why)
