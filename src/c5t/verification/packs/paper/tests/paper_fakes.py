"""Test doubles shared by the paper tests (not collected: no ``test_`` prefix)."""

from __future__ import annotations

from c5t.verification.packs.paper import equations, receipts


def resign(payload: dict[str, object]) -> dict[str, object]:
    """Re-sign a receipt body with the suite's test key, as a human re-approving would."""
    return {**payload, "mac": receipts._sign(payload, receipts.load_key())}


class FakeTTY:
    """A stdin stand-in: says whether it is a terminal and returns one line."""

    def __init__(self, answer: str, *, tty: bool = True) -> None:
        self.answer = answer
        self.tty = tty
        self.reads = 0

    def isatty(self) -> bool:
        return self.tty

    def readline(self) -> str:
        self.reads += 1
        return self.answer + "\n"


def confirming_tty(latex: str, *, crop_sha256: str | None = None) -> FakeTTY:
    """A terminal whose human types the right prefix(es) for ``latex`` and crop."""
    digest = equations.canonical_sha256(equations.canonicalise(latex).srepr)
    answer = digest[:8]
    if crop_sha256 is not None:
        answer += " " + crop_sha256[:8]
    return FakeTTY(answer)
