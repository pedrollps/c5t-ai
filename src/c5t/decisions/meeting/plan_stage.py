"""The plan stage: a chat that goes from meeting to requirements to plan to execution.

The steps, in the owner's order, each one they can step back from:

1. ``meeting``: open talk. Anyone at the table says things (``say``), keeps ideas (``note``,
   sent to memory UNVERIFIED) and asks search, memory or a verification check (``ask``, read
   only, through that machine's own command; see ``machine_calls``), as often as they want.
2. ``requirements``, when they choose: each requirement starts DRAFT with its reasons (a search
   answer, a check's verdict, or their own judgment, each marked as such); they lock it
   (``stage_reqs``).
3. ``plan``: only they move here, with ``make-plan``, and only with at least one LOCKED
   requirement. The draft plan is built from the LOCKED requirements alone; they approve it.
4. ``execution``: after their approval, and while the plan is the one they approved, the machines
   run (``execute``) and every LOCKED requirement that names a check is judged (``judge``).

Talking and asking work in every step. Nothing writes outside the stage folder before the
plan is made and approved. Going back (``goto``, or unlocking a requirement) withdraws the
plan's approval, so a changed requirement always needs a new plan and a new OK.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical

from . import machine_calls
from .errors import DecisionsError
from .stage_claims import Claims
from .stage_reqs import Requirements

MEETING = "meeting"
REQUIREMENTS = "requirements"
PLAN = "plan"
EXECUTION = "execution"
SOURCE = "plan_stage"


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Stage:
    """One plan stage in ``<root>/stages/<id>/``: stage.json, turns.jsonl, calls/NNN/."""

    def __init__(self, root: Path, stage_id: str) -> None:
        if not stage_id or any(c.isspace() or c in "/\\" for c in stage_id):
            raise DecisionsError(f"bad stage id {stage_id!r}")
        self.id = stage_id
        self.path = root / "stages" / stage_id

    # -- state ----------------------------------------------------------------------------

    def open(
        self,
        question: str,
        by: str,
        scope: str = "",
        memory_config: str = "",
        from_stage: Stage | None = None,
        gate_root: str = "",
    ) -> dict[str, Any]:
        if self.path.exists():
            raise DecisionsError(f"stage {self.id} already exists")
        if not question.strip() or not by.strip():
            raise DecisionsError("a stage needs a question and who asks it")
        carried = from_stage.notes() if from_stage else []
        self.path.mkdir(parents=True)
        self._save(
            {
                "id": self.id,
                "question": question,
                "phase": MEETING,
                "opened_by": by,
                "opened_at": now(),
                "scope": scope,
                "memory_config": memory_config,
                "gate_root": gate_root,
                "from_stage": from_stage.id if from_stage else "",
                "turns": 0,
            }
        )
        for note in carried:
            self._turn("note", note["by"], note["text"], carried_from=from_stage.id)
        return self.status()

    def state(self) -> dict[str, Any]:
        try:
            return json.loads((self.path / "stage.json").read_text("utf-8"))
        except (OSError, ValueError) as exc:
            raise DecisionsError(f"stage {self.id} not found") from exc

    def turns(self) -> list[dict[str, Any]]:
        path = self.path / "turns.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]

    def notes(self) -> list[dict[str, Any]]:
        return [t for t in self.turns() if t["kind"] == "note"]

    def status(self) -> dict[str, Any]:
        data, turns = self.state(), self.turns()
        return {
            "stage": self.id,
            "question": data["question"],
            "phase": data["phase"],
            "plan_approved": bool(data.get("plan_approved_sha256")),
            "claims": [
                {"id": c["id"], "mark": c["mark"], "state": c["state"]}
                for c in self.claims().rows().values()
            ],
            "requirements": [
                {"id": r["id"], "status": r["status"], "reasons": len(r["reasons"])}
                for r in self.requirements().rows().values()
            ],
            "turns": len(turns),
            "notes": [
                {"n": t["n"], "by": t["by"], "text": t["text"]}
                for t in turns
                if t["kind"] == "note"
            ],
            "calls": [
                {
                    "n": t["n"],
                    "machine": t["machine"],
                    "argv": t["argv"],
                    "exit": t["exit"],
                    "status": t["status"],
                }
                for t in turns
                if t["kind"] == "ask"
            ],
        }

    # -- turns ----------------------------------------------------------------------------

    def record(self, kind: str, by: str, text: str, **extra: Any) -> dict[str, Any]:
        """Keep a turn written by another step of the stage (execution, the judge)."""
        return self._turn(kind, by, text, **extra)

    def say(self, by: str, text: str) -> dict[str, Any]:
        return self._turn("say", by, text)

    def note(self, by: str, text: str) -> dict[str, Any]:
        return self._turn("note", by, text)

    def ask(self, by: str, argv: list[str]) -> dict[str, Any]:
        """Run a read-only call to another machine and keep its answer as a turn."""
        machine_calls.allowed(argv)
        argv = machine_calls.absolute(argv)
        number = self.state()["turns"] + 1
        folder = self.path / "calls" / f"{number:03d}"
        record = machine_calls.run(argv, folder)
        (folder / "call.json").write_bytes(canonical(record) + b"\n")
        text = f"asked {record['machine']}: {' '.join(argv)}"
        return self._turn(
            "ask",
            by,
            text,
            **{k: record[k] for k in ("machine", "argv", "exit", "status")},
            call=f"calls/{number:03d}/call.json",
        )

    def requirements(self) -> Requirements:
        return Requirements(self.path / "requirements.json", self.state()["opened_by"])

    def claims(self) -> Claims:
        return Claims(self.path / "claims.json")

    def claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        """Keep a claim with its mark (any step); an extrapolation that fails its checks is
        kept as BLOCKED, so it shows but nothing uses it."""
        turns = {t["n"]: t for t in self.turns()}
        row = self.claims().add({**claim, "at": now()}, turns)
        self._turn("claim", claim["by"], f"{row['mark']} claim {row['id']}: {row['state']}")
        return row

    def confirm(self, claim_id: str, by: str, turn: int) -> dict[str, Any]:
        turns = {t["n"]: t for t in self.turns()}
        if turn not in turns:
            raise DecisionsError(f"no turn {turn} in this stage")
        row = self.claims().confirm(claim_id, by, turns[turn], now())
        self._turn("confirm", by, f"{claim_id} confirmed by turn {turn}: now checked")
        return row

    def goto(self, phase: str, by: str) -> dict[str, Any]:
        """The owner moves the stage to the meeting or to requirements, or back to either."""
        self._owner(by)
        if phase not in (MEETING, REQUIREMENTS):
            raise DecisionsError("the plan comes from make-plan, execution from approve-plan")
        return self._move(phase, by)

    def make_plan(self, by: str) -> dict[str, Any]:
        """The owner asks for the plan: it is built from the LOCKED requirements alone."""
        self._owner(by)
        if not self.requirements().locked():
            raise DecisionsError("lock at least one requirement before the plan")
        return self._move(PLAN, by)

    def approve_plan(self, by: str, plan_sha256: str) -> dict[str, Any]:
        """The owner approves the plan as it stands; execution may start."""
        self._owner(by)
        if self.state()["phase"] != PLAN:
            raise DecisionsError("approve-plan comes after make-plan")
        data = self._move(EXECUTION, by)
        data |= {"plan_approved_sha256": plan_sha256, "plan_approved_by": by}
        data["plan_approved_at"] = now()
        self._save(data)
        return data

    def ready_to_execute(self, plan_sha256: str) -> None:
        data = self.state()
        if data["phase"] != EXECUTION or data.get("plan_approved_sha256") != plan_sha256:
            raise DecisionsError("execution waits for an approved plan that has not changed")

    def draft(self, req_id: str, by: str, criterion: str) -> dict[str, Any]:
        self._in(REQUIREMENTS, "draft a requirement")
        row = self.requirements().draft(req_id, by, criterion, now())
        text = f"drafted {req_id} (revision {row['revision']})"
        self._turn("draft", by, text, requirement=req_id)
        return row

    def reason(
        self, req_id: str, by: str, kind: str, text: str = "", turn: int = 0
    ) -> dict[str, Any]:
        """One reason for a requirement; ``turn`` is the stage turn it comes from (0: none)."""
        self._in(REQUIREMENTS, "give a requirement a reason")
        turns = self.turns()
        row_turn = None
        if turn:
            if not 0 < turn <= len(turns):
                raise DecisionsError(f"no turn {turn} in this stage")
            row_turn = turns[turn - 1]
        row = self.requirements().reason(req_id, by, kind, text, row_turn, now())
        self._turn("reason", by, f"{kind} reason for {req_id}", requirement=req_id)
        return row

    def lock(self, req_id: str, by: str) -> dict[str, Any]:
        self._in(REQUIREMENTS, "lock a requirement")
        row = self.requirements().lock(req_id, by, now())
        self._turn("lock", by, f"locked {req_id}", requirement=req_id)
        return row

    def unlock(self, req_id: str, by: str, why: str) -> dict[str, Any]:
        """A changed requirement means a new plan: the stage goes back to requirements."""
        row = self.requirements().unlock(req_id, by, why, now())
        self._turn("unlock", by, f"unlocked {req_id}: {why}", requirement=req_id)
        if self.state()["phase"] in (PLAN, EXECUTION):
            self._move(REQUIREMENTS, by)
        return row

    def remember_saved(self, item_ids: list[str]) -> None:
        """Memory has these note items now; they are not sent again."""
        data = self.state()
        data["saved"] = sorted(set(data.get("saved", [])) | set(item_ids))
        self._save(data)

    # -- helpers --------------------------------------------------------------------------

    def _in(self, phase: str, act: str) -> None:
        now_in = self.state()["phase"]
        if now_in != phase:
            raise DecisionsError(f"go to {phase} to {act} (the stage is in {now_in})")

    def _owner(self, by: str) -> None:
        owner = self.state()["opened_by"]
        if by != owner:
            raise DecisionsError(f"only {owner}, who opened the stage, moves it")

    def _move(self, phase: str, by: str) -> dict[str, Any]:
        """Change step; anything before execution drops the plan's approval."""
        self._turn("goto", by, f"to {phase}", phase=phase)
        data = self.state()
        data["phase"] = phase
        if phase != EXECUTION:
            for key in ("plan_approved_sha256", "plan_approved_by", "plan_approved_at"):
                data.pop(key, None)
        self._save(data)
        return data

    def _turn(self, kind: str, by: str, text: str, **extra: Any) -> dict[str, Any]:
        if not by.strip() or not text.strip():
            raise DecisionsError("a turn needs who and what")
        data = self.state()
        data["turns"] += 1
        row = {"n": data["turns"], "kind": kind, "by": by, "text": text, "at": now(), **extra}
        with (self.path / "turns.jsonl").open("ab") as handle:
            handle.write(canonical(row) + b"\n")
        self._save(data)
        return row

    def _save(self, data: dict[str, Any]) -> None:
        tmp = self.path / "stage.json.tmp"
        tmp.write_bytes(canonical(data) + b"\n")
        tmp.replace(self.path / "stage.json")
