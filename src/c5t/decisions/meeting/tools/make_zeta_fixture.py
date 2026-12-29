"""Writes fixtures/zeta_meeting/: the plan's F3 "done when" meeting, as files.

Question: what damping ratio keeps the ratio-loop step overshoot at or under 5 %? Three
options, each citing a judge receipt; the receipts' verdicts follow the second-order
overshoot formula Mp = exp(-pi * zeta / sqrt(1 - zeta**2)) (tests recompute it).
SYNTHETIC, written on 2026-12-23 to exercise the cycle; not real project data.

    python tools/make_zeta_fixture.py fixtures/zeta_meeting
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from c5t.core.hashing import canonical
from c5t.decisions.meeting.envelopes import Envelope, Kind, Option, Ref

SOURCE = Ref("source", "second-order-step-overshoot-formula")
SEATS = [
    {"name": "owner", "role": "chair", "model": ""},
    {"name": "qwen", "role": "model", "model": "qwen3-local"},
    {"name": "luna", "role": "model", "model": "luna-local"},
    {"name": "Helper", "role": "helper", "model": "cloud-helper"},
]
ZETAS = {"O1": 0.69, "O2": 0.72, "O3": 0.80}
LIMIT_PCT = 5.0


def overshoot_pct(zeta: float) -> float:
    return 100.0 * math.exp(-math.pi * zeta / math.sqrt(1.0 - zeta * zeta))


def receipt_id(option_id: str) -> str:
    return f"rcpt-zeta-{option_id.lower()}"


def receipt_index() -> dict[str, str]:
    return {
        receipt_id(o): "PASS" if overshoot_pct(z) <= LIMIT_PCT else "FAIL" for o, z in ZETAS.items()
    }


def _option(option_id: str, why: str, cost: str) -> Option:
    zeta = ZETAS[option_id]
    return Option(
        id=option_id,
        title=f"zeta = {zeta:.2f} (overshoot {overshoot_pct(zeta):.2f} %)",
        why=why,
        cost=cost,
        number_origin=f"judge receipt {receipt_id(option_id)}: step response simulated",
        evidence=(Ref("receipt", receipt_id(option_id)), SOURCE),
    )


PROPOSALS = (
    (
        "qwen",
        "O1",
        "Smallest damping that reaches the limit, so the fastest rise.",
        "No margin: 5.00 % sits on the limit.",
    ),
    (
        "luna",
        "O2",
        "Keeps about 1 point of margin under 5 % with a small rise-time cost.",
        "Rise time about 4 % longer than O1 (10-90 % rise-time fit).",
    ),
    (
        "qwen",
        "O3",
        "Large margin against gain changes in the belt.",
        "Rise time about 18 % longer than O1 (10-90 % rise-time fit).",
    ),
)
CHALLENGES = (
    ("luna", "O1", "The receipt says 5.004 %, above the 5 % limit: FAIL."),
    ("qwen", "O2", "Does 1 point of margin survive a 10 % plant gain error?"),
    ("luna", "O3", "The extra margin costs rise time the requirement does not ask for."),
)


def _round_one() -> list[Envelope]:
    proposals = [
        Envelope(Kind.PROPOSE, seat, 1, option=_option(option_id, why, cost))
        for seat, option_id, why, cost in PROPOSALS
    ]
    challenges = [
        Envelope(Kind.CHALLENGE, seat, 1, target=target, body=body)
        for seat, target, body in CHALLENGES
    ]
    return proposals + challenges


def envelopes() -> list[Envelope]:
    p1, p2, p3, c1, c2, c3 = _round_one()
    r1 = Envelope(
        Kind.REBUTTAL,
        "qwen",
        2,
        reply_to=c1.id,
        withdraw=True,
        body="Agreed, O1 has no margin; withdrawn.",
    )
    r2 = Envelope(
        Kind.REBUTTAL,
        "luna",
        2,
        reply_to=c2.id,
        body="The gain-error case is a separate judge run; it stays a DRAFT check.",
    )
    r3 = Envelope(
        Kind.REBUTTAL,
        "qwen",
        2,
        reply_to=c3.id,
        body="Kept as the safe option; the owner weighs rise time against margin.",
    )
    note = Envelope(
        Kind.NOTE,
        "Helper",
        2,
        body="Both remaining options pass the receipt; the choice is margin vs speed.",
    )
    ready = [
        Envelope(Kind.CONSENSUS_READY, s, 2, idempotency_key=f"ready-{s}") for s in ("qwen", "luna")
    ]
    return [p1, p2, p3, c1, c2, c3, r1, r2, r3, note, *ready]


FILES = {
    "seats.json": lambda: SEATS,
    "envelopes.json": lambda: [e.to_dict() for e in envelopes()],
    "receipt-index.json": receipt_index,
}

CRITERIA = {
    "R-OS.toml": '[R-OS]\nquantity = "ratio_step_overshoot"\nunit = "percent"\nmax = 5.0\n',
    "R-OS-tampered.toml": '[R-OS]\nquantity = "ratio_step_overshoot"\nunit = "percent"\n'
    "max = 8.0\n",
}


def write(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, make in FILES.items():
        path = folder / name
        path.write_bytes(canonical(make()) + b"\n")
        written.append(path)
    for name, text in CRITERIA.items():
        path = folder / name
        path.write_bytes(text.encode())
        written.append(path)
    return written


if __name__ == "__main__":
    for path in write(Path(sys.argv[1])):
        print(path)
