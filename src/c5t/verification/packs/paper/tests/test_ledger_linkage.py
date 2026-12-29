"""``# EQ:`` references and equation provenance checked against a real ledger."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from test_crop import _corpus

from c5t.verification.packs.paper import check_eq_ledger
from c5t.verification.packs.paper.cli import EXIT_OK, main
from c5t.verification.packs.paper.provenance import ProvenanceError, check_equation_provenance
from c5t.verification.packs.paper.sources import (
    EquationRecord,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    sha256_bytes,
)

PDF, PNG, OTHER = "a" * 64, "b" * 64, "c" * 64

SOURCE = SourceRecord(
    id="pdf:betz",
    kind="local_pdf",
    title="Actuator disc",
    added_at="2026-12-11T00:00:00Z",
    page_count=3,
    page=2,
    pdf_sha256=PDF,
    png_sha256=PNG,
    pdf_path="papers/pdf_betz/source.pdf",
    png_path="papers/pdf_betz/page-2.png",
)

EQUATION = EquationRecord(
    id="pdf:betz#eq:power",
    source="pdf:betz",
    label="eq:power",
    latex="P = A",
    sympy_srepr="Eq(Symbol('P'), Symbol('A'))",
    sympy_latex="P = A",
    page=2,
    symbols=(("P", "W"), ("A", "W")),
    symbols_path="papers/pdf_betz/symbols.toml",
    symbols_sha256=OTHER,
    pdf_sha256=PDF,
    png_sha256=PNG,
    approved_by="Owner",
    approved_at="2026-12-11T00:00:00Z",
    receipt_path="papers/pdf_betz/receipt.json",
    receipt_sha256=OTHER,
)


@pytest.fixture
def store(tmp_path: Path) -> SourceStore:
    ledger = SourceStore(tmp_path)
    ledger.append(SOURCE)
    ledger.append_equation(EQUATION)
    return ledger


def _rewrite(store: SourceStore, text: str) -> None:
    """Hand-edit the ledger and re-seal it, so only the content checks can object."""
    store.path.write_bytes(text.encode("utf-8"))
    store.manifest_path.write_text(sha256_bytes(store.path.read_bytes()) + "\n", encoding="ascii")


def test_valid_source_and_equation(store: SourceStore) -> None:
    text = "# EQ: sources.toml#pdf:betz\n# EQ: sources.toml#pdf:betz#eq:power\n"
    assert check_eq_ledger(text, store) == ()
    check_equation_provenance(EQUATION, store)


def test_missing_id_and_label(store: SourceStore) -> None:
    text = "# EQ: sources.toml#pdf:none\n# EQ: sources.toml#pdf:betz#eq:none\n"
    assert [issue.line for issue in check_eq_ledger(text, store)] == [1, 2]
    missing = replace(EQUATION, id="pdf:betz#eq:none", label="eq:none")
    with pytest.raises(ProvenanceError, match="is not in"):
        check_equation_provenance(missing, store)


def test_missing_ledger_resolves_nothing(tmp_path: Path) -> None:
    assert len(check_eq_ledger("# EQ: sources.toml#pdf:betz", SourceStore(tmp_path))) == 1
    with pytest.raises(ProvenanceError, match="is not in"):
        check_equation_provenance(EQUATION, SourceStore(tmp_path))


@pytest.mark.parametrize(
    "change",
    [{"page": 1}, {"pdf_sha256": OTHER}, {"latex": "P = 2A"}],
)
def test_record_differing_from_ledger(store: SourceStore, change: dict[str, object]) -> None:
    with pytest.raises(ProvenanceError, match="differs"):
        check_equation_provenance(replace(EQUATION, **change), store)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"page": 1}, "is on page 1"),
        ({"pdf_sha256": OTHER}, "pdf_sha256"),
        ({"png_sha256": OTHER}, "png_sha256"),
    ],
)
def test_ledger_entry_disagreeing_with_source(
    store: SourceStore, change: dict[str, object], reason: str
) -> None:
    bad = replace(EQUATION, **change)
    _rewrite(store, SOURCE.to_toml_block() + "\n" + bad.to_toml_block())
    with pytest.raises(ProvenanceError, match=reason):
        check_equation_provenance(bad, store)


def test_equation_without_its_source(store: SourceStore) -> None:
    _rewrite(store, EQUATION.to_toml_block())
    assert len(check_eq_ledger("# EQ: sources.toml#pdf:betz#eq:power", store)) == 1
    with pytest.raises(ProvenanceError, match="not recorded"):
        check_equation_provenance(EQUATION, store)


@pytest.mark.parametrize(
    "text",
    [
        "[[source]\n",
        "[[source]]\nid = 'x'\n",
        SOURCE.to_toml_block() * 2,
        SOURCE.to_toml_block() + EQUATION.to_toml_block() * 2,
    ],
    ids=["bad-toml", "missing-keys", "duplicate-source", "duplicate-equation"],
)
def test_malformed_or_duplicate_ledger_fails_closed(store: SourceStore, text: str) -> None:
    _rewrite(store, text)
    with pytest.raises(SourceStoreError):
        check_eq_ledger("# EQ: sources.toml#pdf:betz", store)
    with pytest.raises(SourceStoreError):
        check_equation_provenance(EQUATION, store)


def test_tampered_ledger_fails_closed(store: SourceStore) -> None:
    store.path.write_bytes(store.path.read_bytes() + b"\n")
    with pytest.raises(SourceStoreError, match="manifest"):
        check_eq_ledger("# EQ: sources.toml#pdf:betz", store)


def test_crop_approved_equation_links_to_ledger(tmp_path: Path) -> None:
    ledger = SourceStore(_corpus(tmp_path, "50,50,300,100"))
    (record,) = ledger.read_equations()
    assert record.crop_sha256 is not None
    assert check_eq_ledger("# EQ: sources.toml#pdf:betz#eq:power", ledger) == ()
    check_equation_provenance(record, ledger)


def test_unapproved_equation_is_not_citable(tmp_path: Path) -> None:
    ledger = SourceStore(_corpus(tmp_path, None, approve=False))
    assert check_eq_ledger("# EQ: sources.toml#pdf:betz", ledger) == ()
    assert len(check_eq_ledger("# EQ: sources.toml#pdf:betz#eq:power", ledger)) == 1


def test_marker_candidate_is_not_citable(tmp_path: Path) -> None:
    root = _corpus(tmp_path, None, approve=False)
    artifact = tmp_path / "marker.md"
    artifact.write_text("$$ P = A $$", encoding="utf-8")
    pdf_file = str(tmp_path / "paper.pdf")
    assert (
        main(["marker", "--pdf", pdf_file, "--page", "1", "--artifact", str(artifact)]) == EXIT_OK
    )
    issues = check_eq_ledger("# EQ: sources.toml#pdf:betz#eq:power", SourceStore(root))
    assert len(issues) == 1
