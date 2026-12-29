"""Runs one flow step (a command, a copy, or a question for the owner) and records what happened."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

from c5t.flows.fill import fill, python
from c5t.flows.flowfile import Step
from c5t.flows.state import now, sha256_file


def run_step(step: Step, ctx: dict, run: Path) -> dict:
    started = time.monotonic()
    if step.kind == "copy":
        rec = _copy(step, ctx, run)
    elif step.kind == "human":
        rec = _human(step, ctx)
    else:
        rec = _command(step, ctx, run)
    return {
        **rec,
        "machine": step.machine,
        "at": now(),
        "seconds": round(time.monotonic() - started, 3),
    }


def _copy(step: Step, ctx: dict, run: Path) -> dict:
    source = Path(fill(step.source, ctx))
    dest = (run / fill(step.dest, ctx)).resolve()
    if not dest.is_relative_to(run.resolve()):
        return {"status": "ERROR", "reason": f"copy target {dest} is outside the run folder"}
    if not source.exists():
        why = f"nothing to copy at {source} (paths start from --root: run in the repo or pass it)"
        return {"status": "ERROR", "reason": why}
    if dest.exists():
        shutil.rmtree(dest) if dest.is_dir() else dest.unlink()
    (shutil.copytree if source.is_dir() else shutil.copy2)(source, dest)
    return {"status": "OK", "reason": f"copied {source} into the run folder"}


def _human(step: Step, ctx: dict) -> dict:
    if step.id in ctx["answers"]:
        return {
            "status": "ANSWERED",
            "reason": f"{ctx['by'][step.id]} chose {ctx['answers'][step.id]}",
        }
    return {"status": "WAITING", "reason": step.ask, "choices": list(step.choices)}


def _has_module(name: str) -> bool:
    probe = [
        python(),
        "-c",
        f"import importlib.util,sys;sys.exit(importlib.util.find_spec({name!r}) is None)",
    ]
    return subprocess.run(probe, capture_output=True, check=False, timeout=60).returncode == 0  # noqa: S603


def _command(step: Step, ctx: dict, run: Path) -> dict:
    if step.needs_module and not _has_module(step.needs_module):
        return {"status": "SKIPPED", "reason": f"tool_missing: {step.needs_module}"}
    argv = [fill(a, ctx) for a in step.run]
    stdin = Path(fill(step.stdin, ctx)).read_text("utf-8") if step.stdin else None
    cwd = fill(step.cwd, ctx) if step.cwd else ctx["root"]
    try:
        done = subprocess.run(  # noqa: S603 - the flow's own fixed argv, no shell
            argv,
            input=stdin,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=step.timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "ERROR", "reason": f"could not run: {exc}", "argv": argv}
    return _result(
        {"argv": argv, "exit": done.returncode, **_save(step.id, done.stdout, run)}, done
    )


def _result(rec: dict, done: subprocess.CompletedProcess) -> dict:
    data = rec.pop("data")
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no output"]
        return {**rec, "status": "ERROR", "reason": f"exit {done.returncode}: {tail[0][:300]}"}
    if isinstance(data, dict) and "status" in data:
        return {**rec, "status": str(data["status"]), "reason": str(data.get("reason", ""))[:300]}
    return {**rec, "status": "OK", "reason": "command finished"}


def _save(step_id: str, stdout: str, run: Path) -> dict:
    (run / "steps").mkdir(exist_ok=True)
    try:
        data = json.loads(stdout)
        out = run / "steps" / f"{step_id}.json"
    except ValueError:
        data, out = None, run / "steps" / f"{step_id}.txt"
    out.write_text(stdout, "utf-8", newline="\n")
    return {"out": out.relative_to(run).as_posix(), "out_sha256": sha256_file(out), "data": data}
