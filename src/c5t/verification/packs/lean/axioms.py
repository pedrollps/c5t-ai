"""Reads Lean's ``#print axioms`` answers and checks them against the three allowed axioms."""

from __future__ import annotations

import re

ALLOWED = frozenset({"propext", "Classical.choice", "Quot.sound"})


def query(theorem: str) -> str:
    """The Lean command that asks which axioms a theorem uses."""
    return f"#print axioms {theorem}"


def parse(output: str, theorem: str) -> frozenset[str] | None:
    """Axioms Lean reports for the theorem, or None if the answer is not in the output."""
    name = re.escape(theorem)
    if re.search(rf"'{name}' does not depend on any axioms", output):
        return frozenset()
    m = re.search(rf"'{name}' depends on axioms:\s*\[([^\]]*)\]", output, re.DOTALL)
    if not m:
        return None
    return frozenset(a.strip() for a in m.group(1).split(",") if a.strip())


def disallowed(used: frozenset[str]) -> list[str]:
    return sorted(used - ALLOWED)
