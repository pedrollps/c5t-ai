"""Adaptive-k cuts at the biggest drop; the router answers obvious turns without a model."""

from c5t.memory.paging.adaptive_k import cut
from c5t.memory.paging.router import SCHEMA, StandIn, route, shortcut


def test_cut_at_the_largest_gap_plus_buffer() -> None:
    assert cut([9.0, 8.8, 8.7, 3.0, 2.9, 2.8], buffer=0) == 3
    assert cut([9.0, 8.8, 8.7, 3.0, 2.9, 2.8], buffer=1) == 4
    assert cut([5.0]) == 1 and cut([]) == 0


def test_rules_route_obvious_turns() -> None:
    assert shortcut("open p000042 and p000007").addresses == [42, 7]
    assert shortcut("/judge run").route == "command"
    assert shortcut("ok valeu").route == "chat"
    assert shortcut("V = 48 V and I = 20 A, P = 960 W?").route == "check"
    assert shortcut("why does src/ratio.py clamp at 0.9?").route == "code"
    assert shortcut("why did the belt slip at high ratio?") is None


def test_one_call_returns_route_and_queries() -> None:
    got = route("why did the belt slip at high ratio?", StandIn())
    assert got.route == "memory" and got.page_in_queries and got.by == "stand-in"
    assert set(SCHEMA["required"]) == {"route", "page_in_queries"}
