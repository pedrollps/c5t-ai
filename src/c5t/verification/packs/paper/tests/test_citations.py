"""Test citations, including valid source and equation reference."""

from __future__ import annotations

from c5t.verification.packs.paper import check_eq


def test_valid_source_and_equation_reference() -> None:
    text = "% # EQ: sources.toml#paper-1\n% # EQ: sources.toml#paper-1#eq1\n"
    issues = check_eq(
        text,
        source_ids={"paper-1"},
        equation_ids={"paper-1#eq1"},
    )
    assert issues == ()


def test_valid_tex_label_reference() -> None:
    text = "% # EQ: main.tex#eq:force\n"
    issues = check_eq(text, tex_labels={"main.tex": ("eq:force",)})
    assert issues == ()


def test_unknown_source_and_label_fail() -> None:
    text = "% # EQ: sources.toml#missing\n% # EQ: main.tex#missing\n"
    issues = check_eq(text, source_ids={"paper-1"}, tex_labels={"main.tex": ("eq:ok",)})
    assert [issue.line for issue in issues] == [1, 2]
    assert "unknown ledger id" in issues[0].reason
    assert "unknown label" in issues[1].reason


def test_unknown_tex_file_fails() -> None:
    issue = check_eq("% # EQ: absent.tex#eq:one\n")[0]
    assert "unknown TeX file" in issue.reason


def test_malformed_reference_fails() -> None:
    issue = check_eq("% # EQ: not-a-reference\n")[0]
    assert "expected" in issue.reason
