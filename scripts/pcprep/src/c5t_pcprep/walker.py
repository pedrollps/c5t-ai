"""Walks PC-CHECKLIST.md step by step: checks run alone, changes wait for a typed yes; resumable."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from collections.abc import Callable
from importlib import resources
from pathlib import Path

ANSWERS_RUN = "Type yes to run it, skip to leave it, or stop: "
ANSWERS_MANUAL = "Type done when you've done it, skip to leave it, or stop: "


def load_steps(path: Path | None = None) -> list[dict]:
    text = (
        path.read_text("utf-8")
        if path
        else resources.files(__package__).joinpath("steps.toml").read_text("utf-8")
    )
    return list(tomllib.loads(text)["step"])


def command_for(step: dict, values: dict[str, str], platform: str = sys.platform) -> list[str]:
    """The step's argv for this system, with {staging} and {packs_python} filled in."""
    raw = step.get("command") or step.get("windows" if platform == "win32" else "linux") or []
    return [part.format(**values) for part in raw]


def plan(steps: list[dict], values: dict[str, str]) -> list[str]:
    """What a walk would do, one line per step, without running anything."""
    lines = []
    for n, step in enumerate(steps, 1):
        how = {"check": "runs by itself", "run": "asks for your yes", "manual": "your step"}
        cmd = " ".join(command_for(step, values))
        lines.append(
            f"{n:2}. {step['title']}  [{how[step['kind']]}]" + (f"\n    {cmd}" if cmd else "")
        )
    return lines


class Walk:
    """One walk. `ask` and `run` are swappable so tests never touch the PC."""

    def __init__(
        self,
        steps: list[dict],
        values: dict[str, str],
        state: Path,
        ask: Callable[[str], str] | None = None,
        run: Callable[[list[str]], int] | None = None,
        say: Callable[[str], None] = print,
        builtins: dict[str, Callable[[], int]] | None = None,
    ) -> None:
        self.steps, self.values, self.state = steps, values, state
        self.ask = ask or (lambda prompt: input(prompt))
        self.say = say
        self.run = run or (lambda argv: subprocess.run(argv, check=False).returncode)  # noqa: S603
        self.builtins = builtins or {}
        self.progress: dict[str, str] = (
            json.loads(state.read_text("utf-8")) if state.is_file() else {}
        )

    def _save(self, step_id: str, result: str) -> None:
        self.progress[step_id] = result
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps(self.progress, indent=2), encoding="utf-8", newline="\n")

    def _answer(self, prompt: str, allowed: tuple[str, ...]) -> str:
        while True:
            got = self.ask(prompt).strip().lower()
            if got in allowed:
                return got

    def _execute(self, step: dict) -> str:
        if step.get("builtin"):
            code = self.builtins[step["builtin"]]()
        else:
            argv = command_for(step, self.values)
            self.say("  running: " + " ".join(argv))
            try:
                code = self.run(argv)
            except OSError as exc:
                self.say(f"  could not start it: {exc}")
                return "failed"
        return "done" if code == 0 else "failed"

    def _one(self, step: dict) -> str:
        self.say(f"\n{step['title']}")
        if step.get("note"):
            self.say(f"  {step['note']}")
        if step["kind"] == "manual":
            return self._answer(ANSWERS_MANUAL, ("done", "skip", "stop"))
        if step["kind"] == "run":
            self.say("  command: " + " ".join(command_for(step, self.values)))
            got = self._answer(ANSWERS_RUN, ("yes", "skip", "stop"))
            if got != "yes":
                return got
        return self._execute(step)

    def go(self) -> dict[str, str]:
        """Run the walk until the end, a stop, or a failed step. Done steps are not repeated."""
        for step in self.steps:
            if self.progress.get(step["id"]) == "done":
                continue
            result = self._one(step)
            if result == "stop":
                self.say("Stopped. Run the walk again to carry on from here.")
                break
            self._save(step["id"], "skipped" if result == "skip" else result)
            if result == "failed":
                self.say("That step failed, so the walk stops here. Fix it and run again.")
                break
        return self.progress
