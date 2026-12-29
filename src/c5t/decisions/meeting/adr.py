"""The decision record in c5t's own ADR format (not MADR), with the meeting's conversation.

The text depends only on the meeting, the decision and the requirement book, so the same
decision always renders to the same bytes (its sha256 can go in a receipt).
"""

from __future__ import annotations

from datetime import UTC, datetime

from .decision import DEFER, Decision
from .envelopes import Envelope, Kind
from .meeting import Meeting, OptionState
from .requirements import RequirementBook


def adr_id(number: int) -> str:
    if number < 1:
        raise ValueError("ADR numbers start at 1")
    return f"ADR-{number:04d}"


def render_adr(number: int, meeting: Meeting, decision: Decision, book: RequirementBook) -> str:
    lines = [f"# {adr_id(number)}: {meeting.question}", ""]
    lines += _header(meeting, decision)
    lines += ["", "## Question", "", meeting.question, "", "## Options", ""]
    for state in meeting.options.values():
        lines += _option(state, decision)
    lines += ["## Decision", "", _decision_line(meeting, decision), ""]
    lines += _locks(decision, book)
    lines += ["## Meeting log", ""]
    lines += [_log_line(n, meeting, e) for n, e in enumerate(meeting.envelopes, start=1)]
    return "\n".join(lines) + "\n"


def _header(meeting: Meeting, decision: Decision) -> list[str]:
    day = datetime.fromtimestamp(decision.decided_at, UTC).date().isoformat()
    outcome = (
        "DEADLOCK"
        if any(e.kind is Kind.DEADLOCK for e in meeting.envelopes)
        else ("CONSENSUS_READY")
    )
    signature = f"hmac-sha256 {decision.signature}" if decision.signature else "none"
    return [
        f"- Status: {'accepted' if decision.accepted else 'proposed'}",
        f"- Date: {day}",
        f"- Approver: {decision.approver.value} ({decision.approver_name})",
        f"- Meeting: {meeting.id}, {meeting.round} of {meeting.max_rounds} rounds, {outcome}",
        f"- External ref: {meeting.external_ref or 'none'}",
        f"- Signature: {signature}",
    ]


def _option(state: OptionState, decision: Decision) -> list[str]:
    option = state.option
    chosen = " (chosen)" if option.id == decision.choice else ""
    withdrawn = " (withdrawn)" if state.withdrawn else ""
    evidence = ", ".join(str(r) for r in option.evidence)
    verdicts = ", ".join(f"{k} {v}" for k, v in sorted(state.verdicts.items())) or "not checked"
    return [
        f"### {option.id}: {option.title}{chosen}{withdrawn}",
        "",
        f"- Why: {option.why}",
        f"- Cost: {option.cost}",
        f"- Where the number comes from: {option.number_origin}",
        f"- Evidence: {evidence}",
        f"- Judge verdicts: {verdicts}",
        f"- Challenges: {len(state.challenges)}, answered {len(state.answered)}",
        "",
    ]


def _decision_line(meeting: Meeting, decision: Decision) -> str:
    if decision.choice == DEFER:
        return f"Deferred. {decision.reason}"
    title = meeting.options[decision.choice].option.title
    extra = " Chosen although a cited receipt says FAIL." if decision.accept_fail else ""
    return f"Chosen: {decision.choice} ({title}). {decision.reason}{extra}"


def _locks(decision: Decision, book: RequirementBook) -> list[str]:
    if not decision.locks:
        return []
    lines = ["## Requirements locked", "", "| Requirement | Revision | sha256 |", "|---|---|---|"]
    for req_id in decision.locks:
        req = book.get(req_id)
        lines.append(f"| {req.id} | {req.revision} | {req.sha256} |")
    return [*lines, ""]


def _log_line(number: int, meeting: Meeting, env: Envelope) -> str:
    about = ""
    if env.option is not None:
        about = f" {env.option.id}"
    elif env.target:
        about = f" on {env.target}"
    elif env.reply_to:
        about = f" to {env.reply_to}" + (" (withdraws)" if env.withdraw else "")
    body = env.body or (env.option.title if env.option else "")
    text = f": {body}" if body else ""
    who = meeting.label(env.seat)
    return f"{number}. [round {env.round}] {env.kind.value} by {who}{about}{text}"
