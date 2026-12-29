"""Ledger shapes: a malformed block is refused, and each kind's keys are exact.

Every test here feeds the store a file it did not write — a hand-edited ledger, a
block with a key from the other kind, a duplicated id — and asserts the store
refuses it. That matters more for a ledger than for ordinary config: the file is
the Base B artifact, so a block that parses *permissively* is a block whose
contents later checks will read differently than they were written.

The manifest is rewritten after each hand edit, so these tests are about the
*parser*, not about tamper detection (which ``test_ledger_integrity.py`` owns).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.verification.packs.paper.sources import (
    EquationRecord,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    SymbolEntry,
    toml_string,
)

DIGEST = "a" * 64
OTHER = "b" * 64


def _write(root: Path, text: str) -> SourceStore:
    """Write a ledger and its matching manifest, as the store would."""
    store = SourceStore(root)
    store.path.write_text(text, encoding="utf-8")
    store._write_manifest()
    return store


def _pdf_block(**overrides: object) -> str:
    fields: dict[str, object] = {
        "id": "pdf:1",
        "kind": "local_pdf",
        "title": "T",
        "page_count": 1,
        "page": 1,
        "pdf_sha256": DIGEST,
        "png_sha256": OTHER,
        "pdf_path": "papers/pdf_1/source.pdf",
        "png_path": "papers/pdf_1/page-1.png",
        "added_at": "2026-01-01T00:00:00Z",
        "labels": [],
    }
    fields.update(overrides)
    lines = ["[[source]]"]
    for key, value in fields.items():
        if isinstance(value, str):
            lines.append(f"{key} = {toml_string(value)}")
        elif isinstance(value, int):
            lines.append(f"{key} = {value}")
        else:
            lines.append(f"{key} = []")
    return chr(10).join(lines) + chr(10)


class TestSourceRecordShapes:
    def _fields(self, **overrides: object) -> dict[str, object]:
        fields: dict[str, object] = {
            "id": "pdf:1",
            "kind": "local_pdf",
            "title": "T",
            "added_at": "2026-01-01T00:00:00Z",
            "page_count": 1,
            "page": 1,
            "pdf_sha256": DIGEST,
            "png_sha256": OTHER,
            "pdf_path": "papers/pdf_1/source.pdf",
            "png_path": "papers/pdf_1/page-1.png",
        }
        fields.update(overrides)
        return fields

    def test_a_pdf_record_cannot_also_carry_a_tex_digest(self) -> None:
        with pytest.raises(SourceStoreError, match="cannot carry tex_sha256"):
            SourceRecord(**self._fields(tex_sha256=DIGEST))

    def test_a_tex_record_cannot_also_carry_a_pdf_digest(self) -> None:
        with pytest.raises(SourceStoreError, match="cannot carry page"):
            SourceRecord(
                id="arxiv:1",
                kind="arxiv",
                title="T",
                tex_sha256=DIGEST,
                tex_path="papers/arxiv_1/main.tex",
                added_at="2026-01-01T00:00:00Z",
                pdf_sha256=OTHER,
            )

    def test_a_pdf_record_missing_a_field_is_refused(self) -> None:
        fields = self._fields()
        del fields["png_sha256"]
        with pytest.raises(SourceStoreError, match="needs png_sha256"):
            SourceRecord(**fields)

    def test_a_non_positive_page_count_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match="page_count"):
            SourceRecord(**self._fields(page_count=0))

    def test_a_page_outside_the_document_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match=r"page must be in 1\.\."):
            SourceRecord(**self._fields(page=2))

    def test_a_pdf_record_reports_its_required_keys(self) -> None:
        required = SourceRecord(**self._fields()).requires()
        assert "pdf_sha256" in required
        assert "tex_sha256" not in required

    def test_a_tex_record_reports_its_required_keys(self) -> None:
        record = SourceRecord(
            id="arxiv:1",
            kind="arxiv",
            title="T",
            tex_sha256=DIGEST,
            tex_path="papers/arxiv_1/main.tex",
            added_at="2026-01-01T00:00:00Z",
        )
        assert "tex_sha256" in record.requires()
        assert "pdf_sha256" not in record.requires()

    def test_a_pdf_record_serialises_to_a_plain_dict(self) -> None:
        payload = SourceRecord(**self._fields()).to_dict()
        assert payload["kind"] == "local_pdf"
        assert payload["png_sha256"] == OTHER
        assert "tex_sha256" not in payload

    def test_an_unused_label_tuple_is_fine(self) -> None:
        assert SourceRecord(**self._fields()).labels == ()

    def test_an_equation_record_demands_an_id_match(self) -> None:
        with pytest.raises(SourceStoreError, match="must be '<source>#<label>'"):
            EquationRecord(
                id="pdf:1#other",
                source="pdf:1",
                label="eq:a",
                latex="x = 1",
                sympy_srepr="Symbol('x')",
                sympy_latex="x",
                page=1,
                symbols=(("x", "m"),),
                symbols_path="papers/pdf_1/symbols.toml",
                symbols_sha256=DIGEST,
                pdf_sha256=DIGEST,
                png_sha256=OTHER,
                approved_by="Owner",
                approved_at="2026-01-01T00:00:00Z",
                receipt_path="papers/pdf_1/receipts/eq_a.approval.json",
                receipt_sha256=OTHER,
            )

    def test_an_equation_record_refuses_a_non_positive_page(self) -> None:
        with pytest.raises(SourceStoreError, match="positive int"):
            EquationRecord(
                id="pdf:1#eq:a",
                source="pdf:1",
                label="eq:a",
                latex="x = 1",
                sympy_srepr="Symbol('x')",
                sympy_latex="x",
                page=0,
                symbols=(("x", "m"),),
                symbols_path="papers/pdf_1/symbols.toml",
                symbols_sha256=DIGEST,
                pdf_sha256=DIGEST,
                png_sha256=OTHER,
                approved_by="Owner",
                approved_at="2026-01-01T00:00:00Z",
                receipt_path="papers/pdf_1/receipts/eq_a.approval.json",
                receipt_sha256=OTHER,
            )

    def test_an_equation_record_refuses_an_empty_symbol_list(self) -> None:
        with pytest.raises(SourceStoreError, match="non-empty tuple"):
            EquationRecord(
                id="pdf:1#eq:a",
                source="pdf:1",
                label="eq:a",
                latex="1 = 1",
                sympy_srepr="Integer(1)",
                sympy_latex="1",
                page=1,
                symbols=(),
                symbols_path="papers/pdf_1/symbols.toml",
                symbols_sha256=DIGEST,
                pdf_sha256=DIGEST,
                png_sha256=OTHER,
                approved_by="Owner",
                approved_at="2026-01-01T00:00:00Z",
                receipt_path="papers/pdf_1/receipts/eq_a.approval.json",
                receipt_sha256=OTHER,
            )

    def test_an_equation_record_refuses_a_duplicate_symbol(self) -> None:
        with pytest.raises(SourceStoreError, match="listed twice"):
            EquationRecord(
                id="pdf:1#eq:a",
                source="pdf:1",
                label="eq:a",
                latex="x = 1",
                sympy_srepr="Symbol('x')",
                sympy_latex="x",
                page=1,
                symbols=(("x", "m"), ("x", "m")),
                symbols_path="papers/pdf_1/symbols.toml",
                symbols_sha256=DIGEST,
                pdf_sha256=DIGEST,
                png_sha256=OTHER,
                approved_by="Owner",
                approved_at="2026-01-01T00:00:00Z",
                receipt_path="papers/pdf_1/receipts/eq_a.approval.json",
                receipt_sha256=OTHER,
            )


class TestSymbolEntry:
    def test_a_valid_entry_renders_one_block(self) -> None:
        text = SymbolEntry(name="P", unit="W", description="power").to_toml_block()
        assert text.startswith("[[symbol]]")
        assert 'name = "P"' in text

    def test_an_empty_name_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match="name"):
            SymbolEntry(name="  ", unit="W", description="d")

    def test_an_empty_unit_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match="unit"):
            SymbolEntry(name="P", unit="", description="d")

    def test_a_name_with_whitespace_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match="whitespace"):
            SymbolEntry(name="a b", unit="W", description="d")


class TestParsedBlocks:
    def test_a_pdf_block_reads_back(self, tmp_path: Path) -> None:
        store = _write(tmp_path, _pdf_block())
        record = store.read()[0]
        assert record.kind == "local_pdf"
        assert record.page_count == 1
        assert record.pdf_sha256 == DIGEST

    def test_a_pdf_block_carrying_a_tex_key_is_refused(self, tmp_path: Path) -> None:
        text = _pdf_block().replace(
            "added_at", 'tex_path = "papers/pdf_1/main.tex"' + chr(10) + "added_at"
        )
        store = _write(tmp_path, text)
        with pytest.raises(SourceStoreError, match="unknown key"):
            store.read()

    def test_a_pdf_block_missing_a_field_is_refused(self, tmp_path: Path) -> None:
        text = _pdf_block()
        lines = [line for line in text.splitlines() if not line.startswith("png_sha256")]
        store = _write(tmp_path, chr(10).join(lines) + chr(10))
        with pytest.raises(SourceStoreError, match="missing png_sha256"):
            store.read()

    def test_an_unknown_kind_is_refused(self, tmp_path: Path) -> None:
        store = _write(tmp_path, _pdf_block().replace('kind = "local_pdf"', 'kind = "pdf"'))
        with pytest.raises(SourceStoreError, match="unknown kind"):
            store.read()

    def test_a_non_table_source_entry_is_refused(self, tmp_path: Path) -> None:
        store = _write(tmp_path, "source = [1]" + chr(10))
        with pytest.raises(SourceStoreError, match="is not a table"):
            store.read()

    def test_a_source_array_of_the_wrong_type_is_refused(self, tmp_path: Path) -> None:
        store = _write(tmp_path, 'source = "x"' + chr(10))
        with pytest.raises(SourceStoreError, match="array of tables"):
            store.read()

    def test_a_duplicate_source_id_is_refused(self, tmp_path: Path) -> None:
        store = _write(tmp_path, _pdf_block() + chr(10) + _pdf_block())
        with pytest.raises(SourceStoreError, match="duplicate source id"):
            store.read()

    def test_non_string_labels_are_refused(self, tmp_path: Path) -> None:
        text = _pdf_block().replace("labels = []", "labels = [1]")
        store = _write(tmp_path, text)
        with pytest.raises(SourceStoreError, match="list of strings"):
            store.read()

    def test_a_label_list_that_is_not_a_list_is_refused(self, tmp_path: Path) -> None:
        text = _pdf_block().replace("labels = []", 'labels = "eq:a"')
        store = _write(tmp_path, text)
        with pytest.raises(SourceStoreError, match="list of strings"):
            store.read()

    def test_a_tex_block_reads_back(self, tmp_path: Path) -> None:
        text = (
            "[[source]]"
            + chr(10)
            + 'id = "arxiv:1"'
            + chr(10)
            + 'kind = "arxiv"'
            + chr(10)
            + 'title = "T"'
            + chr(10)
            + f'tex_sha256 = "{DIGEST}"'
            + chr(10)
            + 'tex_path = "papers/arxiv_1/main.tex"'
            + chr(10)
            + 'added_at = "2026-01-01T00:00:00Z"'
            + chr(10)
            + "labels = []"
            + chr(10)
        )
        assert _write(tmp_path, text).read()[0].kind == "arxiv"

    def test_a_block_that_fails_its_constructor_is_wrapped(self, tmp_path: Path) -> None:
        """The error names the block, so a reader knows which one is wrong."""
        text = _pdf_block(pdf_sha256="nothex")
        store = _write(tmp_path, text)
        with pytest.raises(SourceStoreError, match="source #0"):
            store.read()


class TestParsedEquations:
    def _equation_block(self) -> str:
        return chr(10).join(
            [
                "[[equation]]",
                'id = "pdf:1#eq:a"',
                'source = "pdf:1"',
                'label = "eq:a"',
                'latex = "x = 1"',
                "sympy_srepr = \"Equality(Symbol('x'), Integer(1))\"",
                'sympy_latex = "x = 1"',
                "page = 1",
                'symbols = [["x", "m"]]',
                'symbols_path = "papers/pdf_1/symbols.toml"',
                f'symbols_sha256 = "{DIGEST}"',
                f'pdf_sha256 = "{DIGEST}"',
                f'png_sha256 = "{OTHER}"',
                'approved_by = "Owner"',
                'approved_at = "2026-01-01T00:00:00Z"',
                'receipt_path = "papers/pdf_1/receipts/eq_a.approval.json"',
                f'receipt_sha256 = "{OTHER}"',
            ]
        ) + chr(10)

    def test_an_equation_block_reads_back(self, tmp_path: Path) -> None:
        store = _write(tmp_path, _pdf_block() + chr(10) + self._equation_block())
        record = store.read_equations()[0]
        assert record.id == "pdf:1#eq:a"
        assert record.symbols == (("x", "m"),)

    def test_an_equation_block_missing_a_key_is_refused(self, tmp_path: Path) -> None:
        text = self._equation_block().replace('approved_by = "Owner"' + chr(10), "")
        store = _write(tmp_path, _pdf_block() + chr(10) + text)
        with pytest.raises(SourceStoreError, match="missing approved_by"):
            store.read_equations()

    def test_an_equation_block_with_an_unknown_key_is_refused(self, tmp_path: Path) -> None:
        text = self._equation_block() + 'extra = "x"' + chr(10)
        store = _write(tmp_path, _pdf_block() + chr(10) + text)
        with pytest.raises(SourceStoreError, match="unknown key"):
            store.read_equations()

    def test_symbols_that_are_not_a_list_are_refused(self, tmp_path: Path) -> None:
        text = self._equation_block().replace('symbols = [["x", "m"]]', 'symbols = "x"')
        store = _write(tmp_path, _pdf_block() + chr(10) + text)
        with pytest.raises(SourceStoreError, match="array of"):
            store.read_equations()

    def test_a_symbol_entry_that_is_not_a_pair_is_refused(self, tmp_path: Path) -> None:
        text = self._equation_block().replace('symbols = [["x", "m"]]', 'symbols = [["x"]]')
        store = _write(tmp_path, _pdf_block() + chr(10) + text)
        with pytest.raises(SourceStoreError, match=r"\[name, unit\]"):
            store.read_equations()

    def test_a_duplicate_equation_id_is_refused(self, tmp_path: Path) -> None:
        text = _pdf_block() + chr(10) + self._equation_block() + chr(10) + self._equation_block()
        store = _write(tmp_path, text)
        with pytest.raises(SourceStoreError, match="duplicate equation id"):
            store.read_equations()

    def test_a_non_table_equation_entry_is_refused(self, tmp_path: Path) -> None:
        store = _write(tmp_path, "equation = [1]" + chr(10))
        with pytest.raises(SourceStoreError, match="is not a table"):
            store.read_equations()

    def test_an_equation_array_of_the_wrong_type_is_refused(self, tmp_path: Path) -> None:
        store = _write(tmp_path, 'equation = "x"' + chr(10))
        with pytest.raises(SourceStoreError, match="array of tables"):
            store.read_equations()

    def test_equation_ids_can_be_listed(self, tmp_path: Path) -> None:
        store = _write(tmp_path, _pdf_block() + chr(10) + self._equation_block())
        assert store.equation_ids() == {"pdf:1#eq:a"}

    def test_an_equation_naming_a_non_pdf_source_is_refused(self, tmp_path: Path) -> None:
        tex = (
            "[[source]]"
            + chr(10)
            + 'id = "pdf:1"'
            + chr(10)
            + 'kind = "arxiv"'
            + chr(10)
            + 'title = "T"'
            + chr(10)
            + f'tex_sha256 = "{DIGEST}"'
            + chr(10)
            + 'tex_path = "papers/pdf_1/main.tex"'
            + chr(10)
            + 'added_at = "2026-01-01T00:00:00Z"'
            + chr(10)
            + "labels = []"
            + chr(10)
        )
        store = _write(tmp_path, tex + chr(10) + self._equation_block())
        record = store.read_equations()[0]
        with pytest.raises(SourceStoreError, match="needs a local_pdf source"):
            store.append_equation(record)

    def test_an_equation_with_a_foreign_png_digest_is_refused(self, tmp_path: Path) -> None:
        store = _write(tmp_path, _pdf_block() + chr(10) + self._equation_block())
        record = store.read_equations()[0]
        # The source's png_sha256 is OTHER; claim a different one.
        import dataclasses

        broken = dataclasses.replace(record, png_sha256=DIGEST, id=record.id, label=record.label)
        with pytest.raises(SourceStoreError, match="png_sha256"):
            store.append_equation(broken)

    def test_an_equation_serialises_to_a_plain_dict(self, tmp_path: Path) -> None:
        store = _write(tmp_path, _pdf_block() + chr(10) + self._equation_block())
        payload = store.read_equations()[0].to_dict()
        assert payload["symbols"] == [["x", "m"]]
        assert payload["approved_by"] == "Owner"


class TestPaths:
    def test_a_path_outside_the_root_is_returned_as_posix(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path / "corpus")
        outside = tmp_path / "elsewhere" / "file.bin"
        assert store.relative_path(outside) == outside.as_posix()

    def test_an_append_to_a_ledger_ending_in_one_newline_adds_one_blank(
        self, tmp_path: Path
    ) -> None:
        store = SourceStore(tmp_path)
        store.path.write_bytes(b"# header" + chr(10).encode())
        store._write_manifest()
        store.append(
            SourceRecord(
                id="arxiv:1",
                kind="arxiv",
                title="T",
                tex_sha256=DIGEST,
                tex_path="papers/arxiv_1/main.tex",
                added_at="2026-01-01T00:00:00Z",
            )
        )
        assert store.path.read_bytes().startswith(b"# header\n\n[[source]]")

    def test_an_append_to_a_ledger_with_no_trailing_newline_adds_two(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.path.write_bytes(b"# header")
        store._write_manifest()
        store.append(
            SourceRecord(
                id="arxiv:1",
                kind="arxiv",
                title="T",
                tex_sha256=DIGEST,
                tex_path="papers/arxiv_1/main.tex",
                added_at="2026-01-01T00:00:00Z",
            )
        )
        assert store.path.read_bytes().startswith(b"# header\n\n[[source]]")

    def test_a_ledger_already_ending_in_a_blank_line_gets_no_extra(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.path.write_bytes(b"# header\n\n")
        store._write_manifest()
        store.append(
            SourceRecord(
                id="arxiv:1",
                kind="arxiv",
                title="T",
                tex_sha256=DIGEST,
                tex_path="papers/arxiv_1/main.tex",
                added_at="2026-01-01T00:00:00Z",
            )
        )
        assert store.path.read_bytes().startswith(b"# header\n\n[[source]]")
