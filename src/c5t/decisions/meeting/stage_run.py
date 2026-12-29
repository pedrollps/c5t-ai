"""Execution in the plan stage: the machines run after the plan's OK, then the judge checks.

``execute`` runs one workflow command (``machine_calls.RUNS``) in its own folder under the
stage, only while the stage is in execution and the plan is the one the owner approved.
``judge`` runs, for every LOCKED requirement whose criterion names ``check`` and ``input``,
that check through c5t-check (checks that need nothing still waiting run side by side, up to
``C5T_JUDGE_WORKERS``; the rows come out in the same order as one at a time), and says which
requirements are met. A requirement that names
no check is listed as not judged: the judge never marks it met on its own.
"""

from __future__ import annotations

import os
import tomllib
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical

from . import machine_calls, stage_handoff
from .errors import DecisionsError
from .plan_stage import EXECUTION, Stage


def execute(stage: Stage, by: str, argv: list[str]) -> dict[str, Any]:
    stage.ready_to_execute(stage_handoff.plan_sha256(stage))
    tool = machine_calls.runnable(argv)
    argv = machine_calls.absolute(argv)
    number = stage.state()["turns"] + 1
    folder = stage.path / "runs" / f"{number:03d}"
    record = machine_calls.run(argv, folder, tool)
    (folder / "run.json").write_bytes(canonical(record) + b"\n")
    return stage.record(
        "execute",
        by,
        f"ran {' '.join(argv)}",
        machine=record["machine"],
        exit=record["exit"],
        status=record["status"],
        run=f"runs/{number:03d}/run.json",
    )


def _plan_of(row: dict[str, Any]) -> tuple[str, dict[str, str], list[str]] | None:
    """(check, {source: input}, needs) from a criterion, or None when it names no check.

    ``input = "f.json"`` is one input; an ``[inputs]`` table names one per source (``sim``,
    ``car``, ``lab``...), so real data goes through the same check as the simulation.
    ``needs = ["R-MODEL"]`` judges this requirement only after those are met (a simulation is
    trusted only once its model check passed).
    """
    criterion = tomllib.loads(row["criterion"])
    check, single, table = criterion.get("check"), criterion.get("input"), criterion.get("inputs")
    if not isinstance(check, str):
        return None
    inputs = {"": single} if isinstance(single, str) else {}
    if isinstance(table, dict):
        inputs |= {str(k): v for k, v in table.items() if isinstance(v, str)}
    needs = [str(n) for n in criterion.get("needs", []) if isinstance(n, str)]
    return (check, inputs, needs) if inputs else None


def _needs(row: dict[str, Any]) -> set[str]:
    plan = _plan_of(row)
    return set(plan[2]) if plan else set()


def _order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Requirements another one needs come first; a cycle keeps the rest in their order."""
    done: list[dict[str, Any]] = []
    left = list(rows)
    while left:
        waiting = {r["id"] for r in left}
        pick = next((r for r in left if not _needs(r) & (waiting - {r["id"]})), left[0])
        done.append(pick)
        left.remove(pick)
    return done


WORKERS_ENV = "C5T_JUDGE_WORKERS"  # 1 = one check at a time, as before


def workers() -> int:
    """How many checks run side by side: C5T_JUDGE_WORKERS, else up to 4 (the CPU count)."""
    raw = os.environ.get(WORKERS_ENV, "")
    if raw.strip().isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(4, os.cpu_count() or 1))


def _waves(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Rows in groups: a group needs nothing still waiting, so its checks can run side by side.

    The groups follow ``_order``; a cycle is broken the same way (its first row goes alone and
    is judged as "needs ... met first").
    """
    left, waves = list(rows), []
    while left:
        waiting = {r["id"] for r in left}
        wave = [r for r in left if not _needs(r) & (waiting - {r["id"]})] or [left[0]]
        waves.append(wave)
        left = [r for r in left if r not in wave]
    return waves


class _Judge:
    """One judge run: its folder, the rows so far and which requirements were met."""

    def __init__(self, stage: Stage, number: int) -> None:
        self.stage, self.number = stage, number
        self.root = stage.path.parent.parent
        self.by_id: dict[str, list[dict[str, Any]]] = {}
        self.met: dict[str, bool] = {}

    def wave(self, rows: list[dict[str, Any]], pool: ThreadPoolExecutor) -> None:
        """Judge a group of requirements, their checks side by side, rows kept in order."""
        plans = []
        for row in rows:
            check, inputs, needs = _plan_of(row)
            base = {"id": row["id"], "check": check, "fingerprint": row["locked_sha256"]}
            missing = [n for n in needs if not self.met.get(n)]
            jobs = (
                []
                if missing
                else [
                    pool.submit(self._one, base, source, data)
                    for source, data in sorted(inputs.items())
                ]
            )
            plans.append((row["id"], base, missing, jobs))
        for rid, base, missing, jobs in plans:
            if missing:
                why = f"needs {missing} met first"
                self.by_id[rid] = [base | {"source": "", "status": "", "why": why}]
                self.met[rid] = False
                continue
            judged = [job.result() for job in jobs]
            self.by_id[rid] = judged
            self.met[rid] = all(j["status"] == "PASS" for j in judged)

    def _one(self, base: dict[str, Any], source: str, data: str) -> dict[str, Any]:
        path = Path(data) if Path(data).is_absolute() else self.root / data
        folder = self.stage.path / "judge" / f"{self.number:03d}" / base["id"] / (source or "_")
        record = machine_calls.run(["c5t-check", base["check"], "--input", str(path)], folder)
        judged = base | {"source": source, "status": record["status"]}
        if not record["status"]:  # no verdict: say why, never count it as met
            judged["why"] = record["stderr_tail"].strip()[-300:] or f"exit {record['exit']}"
            if not path.exists():  # say where relative inputs are read from
                where = (
                    "" if Path(data).is_absolute() else f" (relative inputs start at {self.root})"
                )
                judged["why"] = f"input {data} not found{where}"
        return judged


def _gate(run: _Judge, root: str, pool: ThreadPoolExecutor) -> Future[dict[str, Any]] | None:
    """The repo's own gate ('' root: none), started next to the checks; its row is GATE."""
    if not root:
        return None
    folder = run.stage.path / "judge" / f"{run.number:03d}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "gate.json").write_bytes(canonical({"root": root}) + b"\n")
    base = {"id": "GATE", "check": "gate.repo", "fingerprint": ""}
    return pool.submit(run._one, base, "", str(folder / "gate.json"))


def _all(run: _Judge, ordered: list[dict[str, Any]], gate_root: str) -> list[dict[str, Any]]:
    """Every row: the gate's first, then the requirements in the order one at a time gives."""
    with ThreadPoolExecutor(max_workers=workers()) as pool:
        gate_job = _gate(run, gate_root, pool)
        rows = [gate_job.result()] if gate_job else []
        if rows and rows[0]["status"] != "PASS":
            return rows
        for wave in _waves([row for row in ordered if _plan_of(row) is not None]):
            run.wave(wave, pool)
    return rows + [r for row in ordered for r in run.by_id.get(row["id"], [])]


def _complete(run: _Judge, gate: str, pending: list[str]) -> bool:
    return gate == "PASS" and bool(run.met) and not pending and all(run.met.values())


def judge(stage: Stage, by: str) -> dict[str, Any]:
    if stage.state()["phase"] != EXECUTION:
        raise DecisionsError("the judge runs in execution, after the plan's OK")
    stage.ready_to_execute(stage_handoff.plan_sha256(stage))
    number = stage.state()["turns"] + 1
    run = _Judge(stage, number)
    ordered = _order(stage.requirements().locked())
    not_judged = [row["id"] for row in ordered if _plan_of(row) is None]
    gate_root = stage.state().get("gate_root", "")
    rows = _all(run, ordered, gate_root)
    gate = rows[0]["status"] if gate_root else ""
    if gate_root and gate != "PASS":
        not_judged = [row["id"] for row in ordered]
    met = _complete(run, gate, not_judged)
    out = {"met": met, "gate": gate, "judged": rows, "not_judged": not_judged}
    folder = stage.path / "judge" / f"{number:03d}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "judge.json").write_bytes(canonical(out) + b"\n")
    stage.record("judge", by, "met" if met else "not met", **out)
    return out


def _last_fingerprints(stage: Stage) -> dict[str, str] | None:
    last = [t for t in stage.turns() if t["kind"] == "judge"]
    if not last:
        return None
    return {r["id"]: r["fingerprint"] for r in last[-1]["judged"] if r.get("fingerprint")}


def out_of_date(stage: Stage) -> list[str]:
    """Requirements whose last judgment no longer holds: changed, unlocked or never judged."""
    seen = _last_fingerprints(stage)
    if seen is None:
        return []
    locked = {r["id"]: r["locked_sha256"] for r in stage.requirements().locked()}
    stale = {i for i, f in seen.items() if locked.get(i) != f}
    never = {
        i
        for i, r in stage.requirements().rows().items()
        if i in locked and i not in seen and _plan_of(r)
    }
    return sorted(stale | never)
