"""Tests the Lean source reader: comment stripping, declarations, statements, imports."""

import pytest

from c5t.verification.packs.lean import leansource

SRC = """import Mathlib
/-! module doc /- nested -/ still doc -/
namespace A.B

/-- doc -/
def f (x : ℝ) : ℝ := x + 1  -- trailing

theorem t (x : ℝ) (h : 0 ≤ x) : f x = x + 1 := by
  simp [f]

end A.B

lemma top {α : Type} [Inhabited α] : (fun y : α => (y, "a := b")) = fun y => (y, "a := b") := rfl
"""


def test_strip_keeps_lines_and_removes_comments():
    out = leansource.strip(SRC)
    assert out.count("\n") == SRC.count("\n")
    assert "doc" not in out and "trailing" not in out and "nested" not in out


def test_strip_can_blank_strings():
    out = leansource.strip('x "a sorry \\" b" y', blank_strings=True)
    assert "sorry" not in out and out.startswith('x "') and out.endswith('" y')
    assert "sorry" in leansource.strip('x "a sorry" y')


def test_strip_unclosed_comment_and_string():
    assert leansource.strip("a /- never closed").strip() == "a"
    assert leansource.strip('a "open', blank_strings=True).startswith('a "')


def test_declarations_get_namespaces():
    decls = {d.name: d for d in leansource.declarations(SRC)}
    assert set(decls) == {"A.B.f", "A.B.t", "top"}
    assert decls["A.B.f"].kind == "def" and decls["top"].kind == "lemma"


def test_end_of_other_namespace_does_not_pop():
    decls = leansource.declarations("namespace X\nend Y\ndef g : Nat := 1\n")
    assert decls[0].name == "X.g"


def test_statement_stops_at_first_top_level_assign():
    decls = {d.name: d for d in leansource.declarations(SRC)}
    stmt = leansource.statement(decls["A.B.t"].text)
    assert stmt.strip().endswith("f x = x + 1")
    top = leansource.statement(decls["top"].text)
    assert top.count(":=") == 2  # the ones inside strings and brackets are kept


def test_statement_without_assign_raises():
    with pytest.raises(ValueError):
        leansource.statement("theorem t : True")


def test_normalize_and_imports():
    assert leansource.normalize(" a\n\t b  ") == "a b"
    assert leansource.imports("import Mathlib\n-- import Lean\nimport A B\n") == [
        "Mathlib",
        "A",
        "B",
    ]
