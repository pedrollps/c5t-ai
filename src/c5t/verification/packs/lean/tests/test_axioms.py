"""Tests reading #print axioms answers."""

from c5t.verification.packs.lean import axioms


def test_parse_list_over_lines():
    out = "x.lean:9:0: info: 'A.t' depends on axioms: [propext,\n Classical.choice, Quot.sound]"
    assert axioms.parse(out, "A.t") == {"propext", "Classical.choice", "Quot.sound"}


def test_parse_no_axioms_and_missing():
    assert axioms.parse("'A.t' does not depend on any axioms", "A.t") == frozenset()
    assert axioms.parse("'A.u' does not depend on any axioms", "A.t") is None


def test_disallowed_and_query():
    assert axioms.disallowed(frozenset({"propext", "sorryAx", "Lean.ofReduceBool"})) == [
        "Lean.ofReduceBool",
        "sorryAx",
    ]
    assert axioms.query("A.t") == "#print axioms A.t"
