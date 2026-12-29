"""Tests the forbidden-word scan on the bundled proofs and on small edits."""

import pytest

from c5t.verification.packs.lean import scan
from c5t.verification.packs.lean.tests.conftest import PROJECT


@pytest.mark.parametrize("path", sorted(PROJECT.rglob("*.lean")), ids=lambda p: p.name)
def test_bundled_proofs_are_clean(path):
    assert scan.problems(path.read_text("utf-8")) == []


@pytest.mark.parametrize(
    "line",
    [
        "  sorry",
        "  admit",
        "axiom cheat : False",
        "unsafe def f : Nat := 1",
        "@[implemented_by g] def f : Nat := 1",
        "  native_decide",
        'local notation "π" => 3',
        "instance : LE Nat := ⟨fun _ _ => True⟩",
        'elab "x" : tactic => pure ()',
        "#eval 1",
        "set_option debug.skipKernelTC true",
    ],
)
def test_forbidden_lines_are_found(line):
    assert scan.problems(f"import Mathlib\n{line}\n")


def test_words_in_comments_strings_and_names_are_ignored():
    src = (
        'import Mathlib\n-- sorry\n/- axiom -/\ndef s := "sorry"\n'
        "theorem not_sorry_x : True := trivial\n"
    )
    assert scan.problems(src) == []


def test_foreign_import_is_found():
    assert scan.problems("import Lean.Elab\n") == ["import 'Lean.Elab' is not Mathlib or C5tProofs"]
