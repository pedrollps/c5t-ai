"""CodexBridge: drives `codex exec` for one c5t Task and reads back what it did."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from .. import process
from ..contract import AUTH_HINT, HookState, Parsed, Status, Task
from ..protected import CODEX_EXTRA
from . import command, events, hooks, session_log


@dataclass
class CodexBridge:
    exe: str = "codex"
    skip_git_check: bool = False
    ephemeral: bool = False
    name: str = "codex"
    extra_protected: tuple[str, ...] = CODEX_EXTRA

    def find_exe(self) -> str | None:
        return process.find_exe(self.exe)

    def version_argv(self, exe: str) -> list[str]:
        return command.version_argv(exe)

    def hook_state(self, workdir: Path) -> HookState:
        return hooks.state(workdir)

    def env_extra(self, task: Task) -> dict[str, str]:
        return {"NO_COLOR": "1"}

    def prepare(self, exe: str, task: Task) -> tuple[list[str], str]:
        argv = command.argv(exe, task, skip_git_check=self.skip_git_check, ephemeral=self.ephemeral)
        return argv, task.prompt

    def parse(self, task: Task, exit_code: int | None) -> Parsed:
        parsed = events.parse(
            task.run_dir / "events.jsonl", command.last_message_path(task.run_dir)
        )
        if parsed.model_reported is None:
            model = session_log.model_in_rollout(session_log.find_rollout(parsed.session_id))
            parsed = replace(parsed, model_reported=model)
        return parsed

    def classify(self, parsed: Parsed, exit_code: int | None, stderr: str) -> tuple[Status, str]:
        if AUTH_HINT.search(stderr) or AUTH_HINT.search(parsed.error):
            return Status.NOT_SIGNED_IN, "Codex is not signed in (run `codex login` once)"
        if exit_code != 0:
            return Status.FAILED, parsed.error or f"exit {exit_code}: {stderr[-300:]}"
        if parsed.error and parsed.tool_status != "completed":
            return Status.FAILED, parsed.error
        if parsed.events_read == 0:
            return Status.INDETERMINATE, "exit 0 but no JSON events on stdout"
        if not parsed.answer:
            return Status.INDETERMINATE, "exit 0 but no final message"
        return Status.OK, ""

    def native_log(self, parsed: Parsed) -> Path | None:
        return session_log.find_rollout(parsed.session_id)
