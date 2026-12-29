"""AgyBridge: drives Antigravity CLI headless for one c5t Task and reads back what it did."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import process
from ..contract import AUTH_HINT, HookState, Mode, Parsed, Status, Task
from ..protected import AGY_EXTRA, BASE, GIT_EXTRA
from . import command, events, hooks

DONE_OK = "SUCCESS"


@dataclass
class AgyBridge:
    exe: str = "agy"
    prompt_in_argv: bool = False  # fallback if stdin stream-json misbehaves on a version
    name: str = "agy"
    extra_protected: tuple[str, ...] = AGY_EXTRA

    def find_exe(self) -> str | None:
        return process.find_exe(self.exe)

    def version_argv(self, exe: str) -> list[str]:
        return command.version_argv(exe)

    def hook_state(self, workdir: Path) -> HookState:
        return hooks.state(workdir)

    def env_extra(self, task: Task) -> dict[str, str]:
        # A version change in the middle of a run would make the receipt wrong.
        return {"AGY_CLI_DISABLE_AUTO_UPDATE": "true", "NO_COLOR": "1"}

    def prepare(self, exe: str, task: Task) -> tuple[list[str], str]:
        protected_abs = []
        if task.mode is Mode.WRITE:
            pats = (*BASE, *GIT_EXTRA, *self.extra_protected, *task.protected)
            protected_abs = [str(task.workdir / p.rstrip("/")) for p in pats if "*" not in p]
        settings_path = command.write_settings(task, protected_abs)
        argv = command.argv(exe, task, settings_path, prompt_in_argv=self.prompt_in_argv)
        return argv, command.stdin_text(task, prompt_in_argv=self.prompt_in_argv)

    def parse(self, task: Task, exit_code: int | None) -> Parsed:
        stderr = (task.run_dir / "stderr.log").read_text(encoding="utf-8", errors="replace")
        return events.parse(task.run_dir / "events.jsonl", stderr)

    def classify(self, parsed: Parsed, exit_code: int | None, stderr: str) -> tuple[Status, str]:
        if AUTH_HINT.search(stderr) or AUTH_HINT.search(parsed.error):
            return Status.NOT_SIGNED_IN, "Antigravity is not signed in (run `agy` once and sign in)"
        if parsed.tool_status is None:
            if exit_code != 0:
                return Status.FAILED, f"exit {exit_code}: {stderr[-300:]}"
            return Status.INDETERMINATE, "exit 0 but no result event (known agy pipe issue #76)"
        if parsed.tool_status != DONE_OK:
            return Status.FAILED, f"agy status {parsed.tool_status}: {parsed.error}".strip(": ")
        if exit_code != 0:
            return Status.FAILED, f"exit {exit_code} with status SUCCESS"
        if not parsed.answer:
            return Status.INDETERMINATE, "status SUCCESS but empty response"
        return Status.OK, ""

    def native_log(self, parsed: Parsed) -> Path | None:
        return None  # transcript.jsonl location: PC check (see README)
