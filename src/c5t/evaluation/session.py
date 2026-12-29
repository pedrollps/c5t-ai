"""Orchestrate a single timed engineering session."""

from dataclasses import asdict
from time import monotonic

from .case import cases, parse, prompt
from .machines import Machines, save


def run_arm(root, arm, index, model, budget, ask):
    root.mkdir(mode=0o700)
    start = monotonic()
    tools = Machines(root, model, start + budget)
    assisted = arm == "assisted"
    first, final, transfer = cases(index)
    replies = {}
    calls = []

    def turn(stage, case, context):
        raw, rec = ask(tools, stage, prompt(stage, case, context))
        tools.remaining()
        calls.append({k: rec.get(k) for k in ("session_id", "usage", "actions", "model")})
        row = parse(stage, raw, case)
        save(root / (stage + ".json"), row)
        replies[stage] = row
        return row

    try:
        plan = turn("plan", first, {})
        draft = turn("design", first, dict(plan=plan))
        context = dict(original=asdict(first), proposal=draft)
        if assisted:
            context["draft_under_new_supply"] = tools.check("design", final, draft)
        review = turn("review", final, context)
        if assisted:
            context["challenge_id"] = tools.review(draft, review)
        revision = turn("revision", final, dict(context, review=review))
        note = revision["note"]
        if assisted:
            tools.respond(context["challenge_id"], revision["reply"])
            save(root / "final-checks.json", tools.check("revision", final, revision))
            note = tools.recall(note)
        turn("transfer", transfer, dict(unverified_note=note))
        tools.remaining()
        result = dict(status="complete", answers=replies)
    except Exception as exc:
        result = dict(status="failed", error=f"{type(exc).__name__}: {exc}")
    result.update(arm=arm, elapsed=monotonic() - start, calls=calls)
    save(root / "result.json", result)
    return result
