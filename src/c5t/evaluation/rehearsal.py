"""Exercise the protocol using deterministic fixtures without model calls."""

import json

from .case import Case


def scripted(tools, stage, text):
    packet = json.loads(text.splitlines()[-1])
    if stage == "plan":
        row = dict(plan="Check both constraints", question="Maximum initial current?")
    elif stage == "review":
        row = dict(challenge="Higher voltage increases current", check="V/R")
    else:
        c = Case(**packet["brief"])
        r = c.best()
        if stage == "transfer":
            old = int(packet["context"]["unverified_note"].split()[0])
            return json.dumps(dict(previous_ohm=old, ohm=r, explanation="Checked all choices")), {}
        row = dict(ohm=r, **c.metrics(r), reason="fastest feasible", risk="tolerance")
        if stage == "revision":
            row.update(reply="Increase resistance", note=f"{r} ohm selected")
    return json.dumps(row), {}
