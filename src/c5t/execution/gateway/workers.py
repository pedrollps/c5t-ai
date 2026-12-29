"""Worker and helper launchers behind one interface.

A launcher takes a model name and a prompt and returns the answer text. The only kind today
is `cli`: a headless command template from the config (the coding CLI and the helpers are
all entries of this kind), run without a shell. Another kind (an RPC client, say) only has
to provide `run(model, prompt) -> RunResult`.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from c5t.core.process import capture_tool

from . import pi_events
from .config import PROMPT, CommandEntry

MODEL = "{model}"
STDERR_TAIL = 500


@dataclass(frozen=True)
class RunResult:
    text: str
    exit_code: int | None
    latency_ms: int
    timed_out: bool = False
    error: str = ""
    usage: dict[str, object] | None = None  # token counts when the CLI reports them
    model_reported: str | None = None

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.error

    def record(self, name: str) -> dict[str, object]:
        return {
            "adapter": name,
            "exit_code": self.exit_code,
            "latency_ms": self.latency_ms,
            "timed_out": self.timed_out,
        }


# Tells the c5t Pi scope extension this is a worker run: Pi then never trusts the project, so a
# project-local .pi/extensions/ can't load and change a tool call after the hook's check.
WORKER_ENV = "C5T_WORKER"


class Launcher(Protocol):
    name: str

    def run(self, model: str, prompt: str) -> RunResult: ...


class CliLauncher:
    def __init__(
        self,
        entry: CommandEntry,
        cwd: Path,
        timeout_s: float,
        env_extra: dict[str, str] | None = None,
    ) -> None:
        self.name = entry.name
        self.entry = entry
        self.cwd = cwd
        self.timeout_s = timeout_s
        self.env_extra = dict(env_extra or {})

    def argv(self, model: str, prompt: str) -> list[str]:
        """Fill the template. The prompt is one whole argv element, never split or quoted."""
        out = []
        for part in self.entry.command:
            out.append(prompt if part == PROMPT else part.replace(MODEL, model))
        return out

    def run(self, model: str, prompt: str) -> RunResult:
        argv = self.argv(model, prompt)
        started = time.monotonic()
        try:
            done = capture_tool(
                argv,
                cwd=self.cwd,
                env={**os.environ, **self.env_extra, WORKER_ENV: "1"},
                timeout=self.timeout_s,
            )
        except FileNotFoundError:
            return RunResult("", None, _ms(started), error=f"command not found: {argv[0]}")
        except (OSError, ValueError) as exc:
            return RunResult("", None, _ms(started), error=str(exc))
        except subprocess.TimeoutExpired:
            return RunResult("", None, _ms(started), timed_out=True, error="timed out")
        error = (
            "" if done.returncode == 0 else f"exit {done.returncode}: {done.stderr[-STDERR_TAIL:]}"
        )
        if self.entry.output == "pi-json":
            return _from_pi(done.stdout, done.returncode, _ms(started), error)
        return RunResult(done.stdout.strip(), done.returncode, _ms(started), error=error)


def _from_pi(stdout: str, exit_code: int, latency_ms: int, error: str) -> RunResult:
    run = pi_events.read(stdout)
    if not error and run.error:
        error = f"pi stopped: {run.error}"
    if not error and not run.answer:
        error = "pi gave no answer" if run.events else "pi wrote no JSON events"
    return RunResult(run.answer, exit_code, latency_ms, False, error, run.usage, run.model)


def preflight(argv: tuple[str, ...], cwd: Path, timeout_s: float = 30) -> str:
    """Run the worker's check (e.g. scope hook installed) before a turn; empty text = passed."""
    if not argv:
        return ""
    try:
        done = capture_tool(list(argv), cwd=cwd, timeout=timeout_s)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return f"preflight did not run: {type(exc).__name__}"
    return "" if done.returncode == 0 else f"preflight failed (exit {done.returncode})"


def make_launcher(
    entry: CommandEntry, cwd: Path, timeout_s: float, env_extra: dict[str, str] | None = None
) -> Launcher:
    if entry.kind == "cli":
        return CliLauncher(entry, cwd, timeout_s, env_extra)
    raise ValueError(f"unknown launcher kind {entry.kind!r}")


def label(entry: CommandEntry, text: str) -> str:
    """Helper answers show who wrote them, e.g. 'Cloud [LARGE]'."""
    tag = f"{entry.label} [{entry.model.upper()}]" if entry.model else entry.label
    return f"{tag}\n\n{text}"


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
