"""One user turn: decide, run the worker or helper, write the receipt.

Used by the HTTP server and by `c5t-gateway run`. No retry loop for wrong answers: the breaker
of three attempts lives in c5t memory (F4). A worker run that fails outright (crash, timeout)
moves on to the next model when rotation is on. The task budget is checked before each worker
turn and charged after it. With a ``[scheduler]`` in the config, a turn for the local worker
model asks c5t-sched's placer for the GPU slot first: it runs there, on the model's CPU copy
when the slot is busy, or is refused with the reason (``c5t.execution.scheduler.placement``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from c5t.core.hashing import sha256_bytes, sha256_json
from c5t.execution.scheduler.placement import Place, Placer

from .budget import FINISH_NOTE, Budget
from .config import Config
from .messages import check, render_prompt
from .receipts import ReceiptLog, decision_record, git_commit
from .rotation import Rotation
from .router import RouterAnswer, RouterClient
from .routing import Chooser, Decision
from .status_line import status_line
from .workers import Launcher, RunResult, label, make_launcher, preflight


@dataclass(frozen=True)
class TurnResult:
    decision: Decision
    run: RunResult
    content: str
    receipt_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision.record(),
            "ok": self.run.ok,
            "exit_code": self.run.exit_code,
            "error": self.run.error,
            "content": self.content,
            "receipt_id": self.receipt_id,
        }


class Service:
    def __init__(
        self,
        config: Config,
        router: RouterClient,
        receipts: ReceiptLog,
        launchers: dict[str, Launcher] | None = None,
    ) -> None:
        self.config = config
        self.router = router
        self.receipts = receipts
        self.chooser = Chooser(config, router)
        self.launchers = launchers or self._default_launchers()
        self.budget = Budget(config.budget)
        self.rotation = Rotation(config.rotation, config.model_names())
        sched = config.scheduler
        self.placer = Placer.from_config(sched.sched, sched.cpu_model) if sched.sched else None

    def _default_launchers(self) -> dict[str, Launcher]:
        cfg = self.config
        out = {
            "worker": make_launcher(cfg.adapter, cfg.workdir, cfg.worker_timeout_s, cfg.worker_env)
        }
        for name, entry in cfg.helpers.items():
            out[f"helper:{name}"] = make_launcher(entry, cfg.workdir, cfg.worker_timeout_s)
        return out

    def route(self, messages: Any) -> Decision:
        """Decision only, nothing runs. Writes a `route` receipt."""
        messages = check(messages)
        decision, answer = self.chooser.decide(messages)
        self._receipt("route", messages, decision, answer, None, b"")
        return decision

    def review(self, author: str) -> Decision:
        decision = self.chooser.reviewer_for(author)
        self._receipt("route", [], decision, None, None, b"")
        return decision

    def turn(self, messages: Any, task: str = "") -> TurnResult:
        """One user turn; `task` names the task whose budget it spends ('' = no task budget)."""
        messages = check(messages)
        decision, answer = self.chooser.decide(messages)
        note, switches = "", []
        if decision.kind == "helper":
            entry = self.config.helpers[decision.helper]
            launcher = self.launchers[f"helper:{decision.helper}"]
            run = launcher.run(decision.model, decision.text)
            content = label(entry, run.text) if run.text else ""
        else:
            decision, run, note, switches = self._worker_turn(decision, messages, task)
            content = run.text
        if self.config.status_line and run.text:
            content = status_line(decision, len(switches), note) + "\n\n" + content
        extra = {"task": task, "budget": note, "rotation": switches}
        line = self._receipt(
            "turn", messages, decision, answer, run, content.encode("utf-8"), extra
        )
        return TurnResult(decision, run, content, str(line["id"]))

    def _worker_turn(
        self, decision: Decision, messages: list[dict[str, Any]], task: str
    ) -> tuple[Decision, RunResult, str, list[dict[str, object]]]:
        """Preflight, budget, then the worker, rotating to the next model if a run fails."""
        refused = preflight(self.config.worker_preflight, self.config.workdir)
        if refused:
            return decision, RunResult("", None, 0, error=refused), "", []
        prompt = render_prompt(messages, self.config.max_prompt_chars)
        plan = self.budget.plan(task, decision.model, prompt)
        if plan.action == "stop":
            stopped = RunResult("", None, 0, error=f"budget: {plan.reason}")
            return decision, stopped, "budget stop", []
        if plan.action == "finish":
            prompt = f"{FINISH_NOTE}\n\n{prompt}"
        place = self._place(decision.model)
        if place.where == "wait":
            return decision, RunResult("", None, 0, error=f"scheduler: {place.why}"), "", []
        if place.model != decision.model:
            reason = f"{place.where}: {place.why}"
            decision = replace(decision, model=place.model, source="scheduler", reason=reason)
        try:
            decision, run, switches = self._run_rotating(decision, prompt)
        finally:
            if self.placer:
                self.placer.done(place)
        self.budget.spend(task, decision.model, run.usage, prompt, run.text)
        return decision, run, "budget finish" if plan.action == "finish" else "", switches

    def _place(self, model: str) -> Place:
        if self.placer is None:
            return Place(model, "not planned", "no scheduler")
        return self.placer.take(model)

    def _run_rotating(
        self, decision: Decision, prompt: str
    ) -> tuple[Decision, RunResult, list[dict[str, object]]]:
        tries = self.rotation.candidates(decision.model)
        switches: list[dict[str, object]] = []
        run = RunResult("", None, 0, error="no model to try")
        for i, model in enumerate(tries):
            run = self.launchers["worker"].run(model, prompt)
            if (run.ok and run.text) or i + 1 == len(tries):
                break
            why = run.error or ("timed out" if run.timed_out else f"exit {run.exit_code}")
            switches.append(self.rotation.failed(model, tries[i + 1], why).record())
            decision = replace(
                decision, model=tries[i + 1], source="rotation", reason=f"{model} failed: {why}"
            )
        return decision, run, switches

    def _receipt(
        self,
        kind: str,
        messages: list[dict[str, Any]],
        decision: Decision,
        answer: RouterAnswer | None,
        run: RunResult | None,
        content: bytes,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        launcher = "helper:" + decision.helper if decision.helper else "worker"
        agent = self.launchers[launcher].name if run else "router"
        record = decision_record(
            kind,
            decision,
            agent=agent,
            request_sha256=sha256_json(messages),
            response_sha256=sha256_bytes(content) if run else None,
            answer=answer,
            run=run,
            router_model=self.config.router.model,
            commit=git_commit(self.config.workdir) if run else None,
        )
        record["detail"].update({k: v for k, v in (extra or {}).items() if v})
        return self.receipts.append(record)
