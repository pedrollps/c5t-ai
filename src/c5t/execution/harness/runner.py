"""Runs one Task through one bridge: preflight, snapshot, launch, parse, scope check, receipt.

The steps are the same for every vendor CLI; a bridge only says how to build the command,
read the output and find its hook. The runner never raises for a bad run: every outcome,
including a missing tool or a timeout, ends as a RunResult with a receipt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from c5t.core import git
from c5t.core.hashing import sha256_file, sha256_text
from c5t.core.run_folder import RunError, RunFolder

from . import call_line, plan_gate, process, receipt, snapshot
from .contract import HookState, Mode, Parsed, RunResult, Status, Task
from .protected import BASE, GIT_EXTRA, signed, touched


class Bridge(Protocol):
    name: str
    extra_protected: tuple[str, ...]

    def find_exe(self) -> str | None: ...
    def version_argv(self, exe: str) -> list[str]: ...
    def hook_state(self, workdir: Path) -> HookState: ...
    def env_extra(self, task: Task) -> dict[str, str]: ...
    def prepare(self, exe: str, task: Task) -> tuple[list[str], str]: ...  # argv, stdin text
    def parse(self, task: Task, exit_code: int | None) -> Parsed: ...
    def classify(
        self, parsed: Parsed, exit_code: int | None, stderr: str
    ) -> tuple[Status, str]: ...
    def native_log(self, parsed: Parsed) -> Path | None: ...


def protected_for(bridge: Bridge, task: Task) -> tuple[str, ...]:
    extra = (*bridge.extra_protected, *task.protected, *signed(task.workdir))
    return (*BASE, *GIT_EXTRA, *extra)


def run(bridge: Bridge, task: Task) -> RunResult:
    task.run_dir.mkdir(parents=True, exist_ok=True)
    (task.run_dir / "task.md").write_text(task.prompt, encoding="utf-8", newline="\n")
    rec: dict[str, Any] = _start_record(bridge, task)
    early = _preflight(bridge, task, rec)
    if early is not None:
        return early
    return _launch(bridge, task, rec)


def _start_record(bridge: Bridge, task: Task) -> dict[str, Any]:
    return {
        "id": receipt.new_id(),
        "ts_start": receipt.now(),
        "harness": bridge.name,
        "mode": str(task.mode),
        "intent_id": task.intent_id,
        "workdir_commit": git.head(task.workdir),
        "model": {"requested": task.model, "reported": None},
        "sha256": {"prompt": sha256_text(task.prompt)},
        "warnings": [],
    }


def _preflight(bridge: Bridge, task: Task, rec: dict[str, Any]) -> RunResult | None:
    problems = task.problems()
    if problems:
        return _finish(task, rec, Status.FAILED, "; ".join(problems))
    exe = bridge.find_exe()
    rec["tool"] = {"exe": exe, "version": None}
    if exe is None:
        return _finish(task, rec, Status.NOT_INSTALLED, f"{bridge.name} CLI not found")
    env, _ = process.child_env(bridge.env_extra(task))
    rec["tool"]["version"] = process.first_line(bridge.version_argv(exe), task.workdir, env) or None
    if rec["tool"]["version"] is None:
        rec["warnings"].append("tool version unknown (version probe failed)")
    hook = bridge.hook_state(task.workdir)
    rec["hook"] = {"status": hook.status, "where": hook.where}
    rec["warnings"].extend(hook.warnings)
    if task.mode is Mode.WRITE and hook.status != "installed":
        return _finish(
            task,
            rec,
            Status.HOOK_MISSING,
            "write mode needs the c5t scope hook in the tool's hook file",
        )
    if task.mode is Mode.WRITE:
        ok, why = _plan_ok(task)
        if not ok:
            return _finish(task, rec, Status.FAILED, why)
    return None


def _plan_ok(task: Task) -> tuple[bool, str]:
    if task.plan_folder is None:
        return False, "PLAN_NOT_OK: write mode needs a c5t run folder with an OK'd plan"
    try:
        run = RunFolder(task.plan_folder)
    except RunError as exc:
        return False, f"PLAN_NOT_OK: {exc}"
    return plan_gate.check(run, "code")


def _launch(bridge: Bridge, task: Task, rec: dict[str, Any]) -> RunResult:
    exe = rec["tool"]["exe"]
    env, removed = process.child_env(bridge.env_extra(task))
    rec["billing"] = {"route": "own sign-in (subscription)", "env_removed": removed}
    argv, stdin_text = bridge.prepare(exe, task)
    rec["command"] = [argv[0].rsplit("/", 1)[-1].rsplit("\\", 1)[-1], *argv[1:]]
    pats = protected_for(bridge, task)
    before = snapshot.take(task.workdir, pats, skip_paths=[task.run_dir])
    done = process.run(
        argv,
        stdin_text=stdin_text,
        cwd=task.workdir,
        env=env,
        stdout_path=task.run_dir / "events.jsonl",
        stderr_path=task.run_dir / "stderr.log",
        timeout_s=task.timeout_s,
    )
    changes = snapshot.compare(before, snapshot.take(task.workdir, pats, skip_paths=[task.run_dir]))
    rec.update(exit_code=done.exit_code, timed_out=done.timed_out, latency_ms=done.latency_ms)
    parsed = bridge.parse(task, done.exit_code)
    status, error = _status(bridge, task, done, parsed)
    hit = touched(changes.all, pats)
    rec["files"] = {**changes.as_dict(), "protected_touched": hit}
    status, error = _scope(task, status, error, changes.all, hit)
    _record_parsed(rec, parsed, bridge)
    answer = parsed.answer if status is Status.OK else ""
    (task.run_dir / "answer.md").write_text(parsed.answer, encoding="utf-8", newline="\n")
    return _finish(task, rec, status, error, answer)


def _status(bridge: Bridge, task: Task, done: process.Done, parsed: Parsed) -> tuple[Status, str]:
    if done.error:
        return Status.FAILED, done.error
    if done.timed_out:
        return Status.TIMED_OUT, f"no result within {task.timeout_s:g} s, process tree killed"
    stderr = (task.run_dir / "stderr.log").read_text(encoding="utf-8", errors="replace")
    return bridge.classify(parsed, done.exit_code, stderr)


def _scope(
    task: Task, status: Status, error: str, changed: tuple[str, ...], hit: list[str]
) -> tuple[Status, str]:
    if hit:
        return Status.SCOPE_VIOLATION, f"protected files changed: {', '.join(hit[:5])}"
    if task.mode is Mode.READ_ONLY and changed:
        return Status.SCOPE_VIOLATION, f"read-only run changed {len(changed)} file(s)"
    return status, error


def _record_parsed(rec: dict[str, Any], parsed: Parsed, bridge: Bridge) -> None:
    rec["model"]["reported"] = parsed.model_reported
    if rec["model"]["requested"] is None and parsed.model_reported is None:
        rec["warnings"].append("model not requested and not reported by the tool")
    rec.update(
        session_id=parsed.session_id,
        tool_status=parsed.tool_status,
        usage=parsed.usage.as_dict(),
        actions=dict(parsed.actions),
        denied_tools=parsed.denied_tools,
    )
    rec["sha256"]["answer"] = sha256_text(parsed.answer)
    native = bridge.native_log(parsed)
    rec["native_log"] = {
        "path": str(native) if native else None,
        "sha256": sha256_file(native) if native else None,
    }


def _finish(
    task: Task, rec: dict[str, Any], status: Status, error: str, answer: str = ""
) -> RunResult:
    rec.update(status=str(status), error=receipt.short_error(error), ts_end=receipt.now())
    rec["artifacts"] = {
        name: sha256_file(task.run_dir / name)
        for name in ("task.md", "answer.md", "events.jsonl", "stderr.log")
    }
    path = receipt.write(task.run_dir, rec)
    problems = tuple(p for p in (error, call_line.append(task, rec, path)) if p)
    return RunResult(status, answer, rec, path, problems)
