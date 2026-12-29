"""Token budget per task and per worker, with a final reserve kept for writing the result.

Before a worker turn: `plan()` says go, finish (only the reserve is left, so the worker is told to
write its result now) or stop (nothing left). After the turn: `spend()` adds what it used. Token
counts come from the worker's own report; when it reports none, chars / chars_per_token of the
prompt and answer stand in, and the ledger marks that entry as estimated.
"""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from c5t.core.lock import FileLock
from c5t.core.replace import replace

FINISH_NOTE = (
    "Budget note from c5t: only the reserve is left for this task. Write your final result "
    "now (what you did, what is left, what you could not check) and stop."
)


@dataclass(frozen=True)
class BudgetConfig:
    task_tokens: int = 0  # 0 = no budget
    worker_tokens: dict[str, int] = field(default_factory=dict)  # per model name
    reserve_tokens: int = 0
    expected_output: int = 1000  # tokens a turn is expected to write, for the estimate
    chars_per_token: int = 4
    ledger: Path | None = None

    @property
    def on(self) -> bool:
        return bool(self.task_tokens or self.worker_tokens)


@dataclass(frozen=True)
class Plan:
    action: str  # "go", "finish" or "stop"
    reason: str = ""
    left: int | None = None


class Budget:
    def __init__(self, config: BudgetConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._spent: dict[str, dict[str, int]] = {"task": {}, "worker": {}}
        self._estimated: set[str] = set()
        self._load()

    @contextmanager
    def _transaction(self):
        path = self.config.ledger
        with self._lock, FileLock(path) if path is not None else nullcontext():
            self._load()
            yield

    def _tokens(self, length):
        size = self.config.chars_per_token
        return (length + size - 1) // size

    def estimate(self, prompt: str) -> int:
        return self._tokens(len(prompt)) + self.config.expected_output

    def left(self, task: str, model: str) -> int | None:
        """Tokens left before the reserve on the tighter of the two budgets; None = unlimited."""
        with self._transaction():
            return self._remaining(task, model)

    def _remaining(self, task, model):
        lefts = []
        if self.config.task_tokens and task:
            lefts.append(self.config.task_tokens - self._spent["task"].get(task, 0))
        cap = self.config.worker_tokens.get(model)
        if cap:
            lefts.append(cap - self._spent["worker"].get(model, 0))
        return min(lefts) if lefts else None

    def plan(self, task: str, model: str, prompt: str) -> Plan:
        left = self.left(task, model)
        if left is None:
            return Plan("go")
        need, reserve = self.estimate(prompt), self.config.reserve_tokens
        if left <= 0:
            return Plan("stop", "budget spent, reserve included", left)
        if left - reserve >= need:
            return Plan("go", left=left)
        return Plan("finish", f"{left} tokens left (reserve {reserve}): write the result", left)

    def spend(self, task: str, model: str, usage: dict | None, prompt: str, answer: str) -> int:
        """Add one turn's tokens; returns the count used."""
        used, estimated = _total(usage), False
        if used is None:
            used = self._tokens(len(prompt) + len(answer))
            estimated = True
        with self._transaction():
            if task:
                self._spent["task"][task] = self._spent["task"].get(task, 0) + used
                if estimated:
                    self._estimated.add(task)
            self._spent["worker"][model] = self._spent["worker"].get(model, 0) + used
            self._save()
        return used

    def snapshot(self) -> dict:
        with self._transaction():
            return {
                "spent": json.loads(json.dumps(self._spent)),
                "estimated_tasks": sorted(self._estimated),
            }

    def _load(self) -> None:
        path = self.config.ledger
        if path is None or not path.is_file():
            return
        data = json.loads(path.read_text("utf-8"))
        self._spent = {k: dict(data.get("spent", {}).get(k, {})) for k in ("task", "worker")}
        for counts in self._spent.values():
            if any(type(n) is not int or n < 0 for n in counts.values()):
                raise ValueError("invalid token ledger")
        self._estimated = set(data.get("estimated_tasks", []))

    def _save(self) -> None:
        path = self.config.ledger
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        payload = {"spent": self._spent, "estimated_tasks": sorted(self._estimated)}
        tmp.write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8", newline="\n"
        )
        replace(tmp, path)


def _total(usage: dict | None) -> int | None:
    """total_tokens, or input + output, from the worker's own count."""
    if not usage:
        return None
    total = usage.get("total_tokens")
    if type(total) is int and total >= 0:
        return total
    counts = []
    for aliases in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")):
        valid = [n for key in aliases if type(n := usage.get(key)) is int and n >= 0]
        if valid:
            counts.append(max(valid))
    return sum(counts) if counts else None
