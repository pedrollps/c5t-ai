"""A made-up but repeatable session for the replay: questions in topic runs, with one-off turns.

Real sessions stay on a topic for a while, come back to earlier topics, and sometimes ask a
one-off thing. This makes such a sequence from a question set with known answers (each
question names the notes that answer it): topics are the answer notes' files, picked with a
Zipf-like skew; a run of 2-8 turns stays on one topic; a share of turns are one-off questions
(no answer, or a note asked once), which test that a burst of one-time pages doesn't flush the
useful ones (ARC's scan resistance). Same seed, same session.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class Turn:
    question: str
    needs: list[str]  # note ids the main model will ask for
    kind: str  # topic, one-off


def session(
    questions: list[dict],
    note_ids: list[str],
    turns: int = 400,
    one_off: float = 0.15,
    seed: int = 26,
) -> list[Turn]:
    rnd = random.Random(seed)  # noqa: S311 (a repeatable session, not security)
    answered = [q for q in questions if q.get("gold")]
    unanswered = [q for q in questions if not q.get("gold")]
    topics: defaultdict[str, list[dict]] = defaultdict(list)
    for q in answered:
        topics[q["gold"][0].rsplit("-", 1)[0]].append(q)
    names = sorted(topics, key=lambda t: (-len(topics[t]), t))
    weights = [1 / (rank + 1) ** 1.1 for rank in range(len(names))]
    out: list[Turn] = []
    while len(out) < turns:
        if rnd.random() < one_off:
            out.append(_one_off(rnd, unanswered, note_ids))
            continue
        topic = topics[rnd.choices(names, weights)[0]]
        for _ in range(rnd.randint(2, 8)):
            q = topic[min(int(rnd.expovariate(0.5)), len(topic) - 1)]
            out.append(Turn(q["q"], list(q["gold"]), "topic"))
    return out[:turns]


def _one_off(rnd: random.Random, unanswered: list[dict], note_ids: list[str]) -> Turn:
    if unanswered and rnd.random() < 0.5:
        return Turn(rnd.choice(unanswered)["q"], [], "one-off")
    note = rnd.choice(note_ids)
    return Turn(f"show {note}", [note], "one-off")


def reading(notes: list[dict], turns: int = 1000, jump: float = 0.2, seed: int = 26) -> list[Turn]:
    """Reading through files: mostly the next page of the same file, sometimes a jump to a
    page elsewhere (a third of jumps go back to a page read before). The question is the note's
    own first words, as someone quoting the plan would ask."""
    rnd = random.Random(seed)  # noqa: S311 (a repeatable session, not security)
    order = sorted(notes, key=lambda n: n["id"])
    where = {n["id"]: i for i, n in enumerate(order)}
    read: list[str] = []
    at = rnd.randrange(len(order))
    out = []
    for _ in range(turns):
        if rnd.random() < jump or at + 1 >= len(order):
            back = read and rnd.random() < 1 / 3
            at = where[rnd.choice(read)] if back else rnd.randrange(len(order))
        else:
            at += 1
        note = order[at]
        read.append(note["id"])
        words = " ".join(note["text"].split()[:12])
        out.append(Turn(words, [note["id"]], "reading"))
    return out
