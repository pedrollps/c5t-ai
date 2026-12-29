"""One status line per turn (mode, model, how it was picked, confidence), off unless switched on.

The owner still has to OK this line (c5t 11.12 proposal), so `gateway.status_line` is false by
default and the answer stays exactly what the worker wrote.
"""

from __future__ import annotations

from .routing import Decision


def status_line(decision: Decision, switches: int = 0, budget: str = "") -> str:
    parts = [decision.kind, decision.model, decision.source]
    if decision.confidence is not None:
        parts.append(f"{decision.confidence:.2f}")
    if switches:
        parts.append(f"rotated {switches}x")
    if budget:
        parts.append(budget)
    return "[c5t] " + " · ".join(parts)
