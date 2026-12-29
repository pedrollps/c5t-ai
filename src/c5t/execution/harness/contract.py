"""The harness contract: what c5t hands a bridge (Task) and what it gets back (RunResult).

Every bridge takes a Task, never raises, and returns a RunResult. A failed run is "not OK,
no score": status says why, and the judge never reads an answer from a run that is not OK.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from c5t.core.call_record import ROLES


class Mode(StrEnum):
    READ_ONLY = "read-only"  # plan, review, questions: the agent may read, never change
    WRITE = "write"  # the agent may edit the worktree, only with the scope hook in place


class Status(StrEnum):
    OK = "OK"
    FAILED = "FAILED"  # the tool ran and said it failed, or gave no answer
    TIMED_OUT = "TIMED_OUT"
    SCOPE_VIOLATION = "SCOPE_VIOLATION"  # changed files in read-only, or touched a protected file
    NOT_INSTALLED = "NOT_INSTALLED"
    NOT_SIGNED_IN = "NOT_SIGNED_IN"
    HOOK_MISSING = "HOOK_MISSING"  # write mode asked for, but the scope hook is not installed
    INDETERMINATE = "INDETERMINATE"  # exit 0 but output missing or unreadable


MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}$")
AUTH_HINT = re.compile(
    r"(not logged in|not signed in|login required|authentication required|please (log|sign) in"
    r"|unauthori[sz]ed|\b401\b|run `?\w+ login)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Task:
    """One job for an outside agent. The prompt goes to the tool on stdin, never in argv."""

    prompt: str
    workdir: Path
    run_dir: Path  # where task.md, answer.md, events.jsonl, stderr.log, receipt.json go
    mode: Mode = Mode.READ_ONLY
    model: str | None = None  # None = the tool's own default; the receipt says so
    timeout_s: float = 1800.0
    protected: tuple[str, ...] = ()  # extra protected patterns on top of the bridge's own
    intent_id: str | None = None  # c5t intent this run belongs to, copied into the receipt
    role: str | None = None  # author, reviewer, router or helper; goes in the call record
    run_id: str | None = None  # the c5t run folder's id, if the run has one
    call_log: Path | None = None  # shared calls.jsonl; None = run_dir / "calls.jsonl"
    plan_folder: Path | None = None  # c5t run folder with the OK'd plan; needed in write mode

    def problems(self) -> list[str]:
        out = []
        if not self.prompt.strip():
            out.append("empty prompt")
        if self.model is not None and not MODEL_RE.match(self.model):
            out.append(f"model name not allowed: {self.model!r}")
        if not self.workdir.is_dir():
            out.append(f"workdir is not a folder: {self.workdir}")
        if self.timeout_s <= 0:
            out.append("timeout must be positive")
        if self.role is not None and self.role not in ROLES:
            out.append(f"role must be one of {ROLES}")
        return out

    @property
    def calls_path(self) -> Path:
        return self.call_log if self.call_log is not None else self.run_dir / "calls.jsonl"


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None

    def as_dict(self) -> dict[str, int | None]:
        return {
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
        }


@dataclass(frozen=True)
class Parsed:
    """What a bridge read out of its tool's output, before the scope check."""

    answer: str = ""
    session_id: str | None = None
    model_reported: str | None = None
    usage: Usage = field(default_factory=Usage)
    tool_status: str | None = None  # the tool's own word for how it ended
    error: str = ""
    denied_tools: int = 0  # tool calls the tool itself refused (agy soft-deny)
    actions: dict[str, int] = field(default_factory=dict)  # e.g. {"command_execution": 3}
    events_read: int = 0  # JSON events found in the tool's output


@dataclass(frozen=True)
class HookState:
    status: str  # "installed", "missing" or "unknown"
    where: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunResult:
    status: Status
    answer: str
    receipt: dict[str, object]
    receipt_path: Path | None
    problems: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.status is Status.OK
