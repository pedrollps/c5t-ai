"""Moves a flow forward step by step; stops at a question or a status it doesn't go on from."""

from __future__ import annotations

from pathlib import Path

from c5t.flows import state as st
from c5t.flows.fill import FillError
from c5t.flows.flowfile import Flow, FlowError, load
from c5t.flows.steps import run_step

ALWAYS_ON = ("ANSWERED", "SKIPPED")


def start(name: str, run: Path, root: Path, params: dict, paths: dict) -> dict:
    flow = load(name)
    unknown = (set(params) - set(flow.params)) | (set(paths) - set(flow.paths))
    if unknown:
        raise FlowError(f"flow {flow.name} has no parameter or path {', '.join(sorted(unknown))}")
    st.new(run, flow, root, {**flow.params, **params}, {**flow.paths, **paths})
    return advance(run)


def answer(run: Path, step_id: str, value: str, by: str, note: str) -> dict:
    """Records the owner's answer to a waiting question; the flow never answers for them."""
    state = st.load(run)
    flow = load(state["flow_folder"])
    st.check(run, state, flow)
    step = flow.step(step_id)
    if step.kind != "human" or not _open(flow, state, step_id):
        raise FlowError(f"step {step_id} is not a question that is waiting")
    if not by.strip() or (step.choices and value not in step.choices):
        raise FlowError(f"answer needs --by and one of: {', '.join(step.choices) or 'any text'}")
    for later in _after(flow, step_id):  # a refused answer: the steps after it run again
        state["steps"].pop(later, None)
    state["answers"][step_id] = {"value": value, "by": by, "note": note, "at": st.now()}
    st.save(run, state)
    return advance(run)


def _after(flow, step_id: str) -> list[str]:
    ids = [s.id for s in flow.steps]
    return ids[ids.index(step_id) + 1 :]


def _open(flow, state: dict, step_id: str) -> bool:
    """Waiting, or answered but refused: the first step after it stopped and none went on."""
    rec = state["steps"].get(step_id, {}).get("status")
    if rec == "WAITING":
        return True
    later = [state["steps"].get(i) for i in _after(flow, step_id)]
    ran = [r for r in later if r]
    return (
        rec == "ANSWERED"
        and len(ran) == 1
        and ran[0] is later[0]
        and ran[0]["status"] in ("ERROR", "FAIL", "INDETERMINATE")
    )


def advance(run: Path) -> dict:
    state = st.load(run)
    flow = load(state["flow_folder"])
    st.check(run, state, flow)
    for step in flow.steps:
        rec = state["steps"].get(step.id)
        if rec and rec["status"] in (*step.go_on, *ALWAYS_ON):
            continue
        try:
            rec = run_step(step, _context(run, state), run)
        except (FillError, OSError) as exc:
            rec = {"status": "ERROR", "reason": str(exc), "machine": step.machine, "at": st.now()}
        state["steps"][step.id] = rec
        st.save(run, state)
        if rec["status"] not in (*step.go_on, *ALWAYS_ON):
            return summary(
                flow, state, "waiting" if rec["status"] == "WAITING" else "stopped", step.id
            )
    return summary(flow, state, "finished", "")


def status(run: Path) -> dict:
    state = st.load(run)
    flow = load(state["flow_folder"])
    waiting = [i for i, r in state["steps"].items() if r["status"] == "WAITING"]
    return summary(flow, state, "waiting" if waiting else "as saved", waiting[0] if waiting else "")


def overall(rows: list[dict], where: str) -> str:
    """WAITING while the owner's answer is due (the run isn't over); else ERROR, FAIL or
    INDETERMINATE when a step says so (worst first), else DONE."""
    if where == "waiting":
        return "WAITING"
    statuses = {r["status"] for r in rows}
    return next((x for x in ("ERROR", "FAIL", "INDETERMINATE") if x in statuses), "DONE")


def summary(flow: Flow, state: dict, where: str, at: str) -> dict:
    rows = [
        {
            "step": s.id,
            "machine": s.machine,
            "about": s.about,
            **{k: state["steps"][s.id].get(k, "") for k in ("status", "reason")},
        }
        for s in flow.steps
        if s.id in state["steps"]
    ]
    out = {
        "flow": flow.name,
        "status": overall(rows, where),
        "state": where,
        "at": at,
        "steps": rows,
        "not_run": [s.id for s in flow.steps if s.id not in state["steps"]],
    }
    if where == "waiting":
        out["question"] = {
            "step": at,
            "ask": flow.step(at).ask,
            "choices": list(flow.step(at).choices),
        }
    return out


def _context(run: Path, state: dict) -> dict:
    answers = state["answers"]
    return {
        "python": "",
        "root": state["root"],
        "run": str(run.resolve()),
        "flow": state["flow_folder"],
        "params": state["params"],
        "paths": state["paths"],
        "outs": {
            i: str(run.resolve() / r["out"]) for i, r in state["steps"].items() if r.get("out")
        },
        "answers": {i: a["value"] for i, a in answers.items()},
        "by": {i: a["by"] for i, a in answers.items()},
        "notes": {i: a["note"] or "no reason given" for i, a in answers.items()},
    }
