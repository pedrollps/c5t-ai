"""Store tests: append-only ledger, safe ids, deterministic labels."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from c5t.verification.packs.paper.sources import (
    SourceExistsError,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    extract_labels,
    now_utc,
    safe_paper_id,
    sha256_bytes,
    sha256_text,
)

SAMPLE_TEX = r"""\documentclass{article}
\begin{document}
\begin{equation}\label{eq:control}
E = mc^2
\end{equation}
\begin{equation}
\label{eq:fisica}
\end{equation}
\end{document}
"""


def _record(**overrides: object) -> SourceRecord:
    """A valid record with one field replaceable per test."""
    kwargs: dict[str, object] = {
        "id": "arxiv:2404.03647",
        "kind": "arxiv",
        "title": "Control",
        "tex_sha256": sha256_text("tex"),
        "tex_path": "papers/arxiv_2404.03647/main.tex",
        "added_at": "2026-01-01T00:00:00Z",
        "labels": ("eq:a", "eq:b"),
    }
    kwargs.update(overrides)
    return SourceRecord(**kwargs)  # type: ignore[arg-type]


def _write_ledger(root: Path, text: str) -> None:
    """Write a ledger and the matching manifest, as the store would."""
    path = root / "sources.toml"
    path.write_text(text, encoding="utf-8")
    (root / "sources.toml.sha256").write_text(
        sha256_bytes(path.read_bytes()) + chr(10), encoding="ascii"
    )


class TestSafePaperId:
    def test_colon_and_slashes_become_a_single_name(self) -> None:
        assert safe_paper_id("arxiv:2404.03647") == "arxiv_2404.03647"

    @pytest.mark.parametrize(
        "hostile",
        [
            "../../etc/passwd",
            "arxiv:../../etc",
            "/abs/path",
            "..",
            ".",
            "a/b/c",
            "C:" + chr(92) + "win",
            chr(92) * 2 + "..etc",
        ],
    )
    def test_hostile_ids_stay_inside_the_root(self, hostile: str) -> None:
        try:
            name = safe_paper_id(hostile)
        except SourceStoreError:
            return  # refusing is the other acceptable answer
        assert chr(92) not in name
        assert chr(92) not in name
        assert name not in {".", ".."}
        assert not name.startswith(".")

    def test_version_suffix_is_preserved(self) -> None:
        assert safe_paper_id("arxiv:2404.03647v2") == "arxiv_2404.03647v2"

    def test_empty_or_punctuation_only_id_is_refused(self) -> None:
        for hostile in ["", "   ", "...", "///"]:
            with pytest.raises(SourceStoreError, match="usable in a path"):
                safe_paper_id(hostile)


class TestExtractLabels:
    def test_labels_are_found_in_document_order(self) -> None:
        assert extract_labels(SAMPLE_TEX) == ["eq:control", "eq:fisica"]

    def test_labels_are_deduplicated_keeping_first_occurrence(self) -> None:
        tex = r"\label{eq:b} \label{eq:a} \label{eq:b}"
        assert extract_labels(tex) == ["eq:b", "eq:a"]

    def test_whitespace_and_star_are_tolerated(self) -> None:
        tex = r"\label*{eq:starred} \label  {eq:spaced}"
        assert extract_labels(tex) == ["eq:starred", "eq:spaced"]

    def test_no_labels_is_an_empty_list(self) -> None:
        assert extract_labels(r"\documentclass{article}") == []

    def test_empty_label_is_dropped(self) -> None:
        assert extract_labels(r"\label{}") == []

    def test_sha256_is_lowercase_hex_of_utf8(self) -> None:
        digest = sha256_text("abc")
        assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        assert len(sha256_text("dinamica ok")) == 64


class TestStoreAppend:
    def test_first_append_creates_a_ledger_with_a_header(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        text = store.path.read_text(encoding="utf-8")
        assert text.startswith("# c5t-paper provenance ledger")
        assert text.count("[[source]]") == 1

    def test_appended_ledger_parses_back(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        record = _record()
        store.append(record)
        assert store.read() == [record]

    def test_second_append_preserves_the_first_block_byte_for_byte(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        before = store.path.read_text(encoding="utf-8")
        store.append(_record(id="arxiv:2504.16074", title="Fisica"))
        after = store.path.read_text(encoding="utf-8")
        assert after.startswith(before)
        assert after.count("[[source]]") == 2
        assert [record.id for record in store.read()] == ["arxiv:2404.03647", "arxiv:2504.16074"]

    def test_duplicate_id_is_refused_and_ledger_unchanged(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        before = store.path.read_text(encoding="utf-8")
        with pytest.raises(SourceExistsError, match="already recorded"):
            store.append(_record(title="Other"))
        assert store.path.read_text(encoding="utf-8") == before

    def test_titles_with_quotes_and_backslashes_round_trip(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        title = 'A "quoted" ' + chr(92) + " title"
        store.append(_record(title=title))
        assert store.read()[0].title == title
        # And tomllib agrees, so the file is really TOML, not just self-consistent.
        with store.path.open("rb") as handle:
            assert tomllib.load(handle)["source"][0]["title"] == title

    def test_labels_round_trip_as_a_list(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(labels=("eq:control", "eq:fisica")))
        assert store.read()[0].labels == ("eq:control", "eq:fisica")

    def test_empty_ledger_when_file_is_missing(self, tmp_path: Path) -> None:
        assert SourceStore(tmp_path / "nowhere").read() == []

    def test_malformed_toml_is_reported_as_a_store_error(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        _write_ledger(tmp_path, "[[source]" + chr(10))
        with pytest.raises(SourceStoreError, match="not valid TOML"):
            store.read()

    def test_unknown_top_level_key_is_reported(self, tmp_path: Path) -> None:
        _write_ledger(tmp_path, "extra = 1" + chr(10))
        with pytest.raises(SourceStoreError, match="unknown top-level key"):
            SourceStore(tmp_path).read()

    def test_missing_key_in_a_block_is_reported(self, tmp_path: Path) -> None:
        _write_ledger(tmp_path, "[[source]]" + chr(10) + 'id = "x"' + chr(10))
        with pytest.raises(SourceStoreError, match="missing"):
            SourceStore(tmp_path).read()

    def test_unknown_key_in_a_block_is_reported(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        text = store.path.read_text(encoding="utf-8").replace(
            "labels = ", 'extra = "x"' + chr(10) + "labels = "
        )
        # Drop the manifest first: this test is about the *parser*, and an
        # edit under a live manifest would be caught earlier, by design
        # (see test_ledger_integrity.py::TestTamper).
        store.manifest_path.unlink()
        store.path.write_text(text, encoding="utf-8")
        store.manifest_path.write_text(
            sha256_bytes(store.path.read_bytes()) + chr(10), encoding="ascii"
        )
        with pytest.raises(SourceStoreError, match="unknown key"):
            store.read()


class TestStoreFiles:
    def test_store_tex_writes_main_tex_under_the_safe_id(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        target = store.store_tex("arxiv:2404.03647", r"\documentclass{article}")
        assert target == tmp_path / "papers" / "arxiv_2404.03647" / "main.tex"
        with target.open(encoding="utf-8", newline="") as handle:
            assert handle.read().startswith(r"\documentclass")

    def test_relative_tex_path_is_posix_and_root_relative(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        target = store.store_tex("arxiv:2404.03647", "x")
        assert store.relative_tex_path(target) == "papers/arxiv_2404.03647/main.tex"

    def test_store_tex_cannot_escape_the_root(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        target = store.store_tex("../../escaped", "x")
        assert (tmp_path / "papers") in target.parents

    def test_record_serialises_to_a_plain_dict(self) -> None:
        payload = _record().to_dict()
        assert payload["labels"] == ["eq:a", "eq:b"]
        json.dumps(payload)


class TestSourceRecord:
    def test_unknown_kind_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match="unknown kind"):
            _record(kind="pdf")

    @pytest.mark.parametrize("bad", ["", "  ", "abc", "Z" * 64])
    def test_bad_digest_is_refused(self, bad: str) -> None:
        with pytest.raises(SourceStoreError, match="sha256"):
            _record(tex_sha256=bad)

    def test_empty_title_is_refused(self) -> None:
        with pytest.raises(SourceStoreError, match="title"):
            _record(title="")

    def test_labels_must_be_a_tuple_of_strings(self) -> None:
        with pytest.raises(SourceStoreError, match="labels"):
            _record(labels=["eq:a"])  # type: ignore[arg-type]

    def test_now_utc_is_a_second_precision_z_timestamp(self) -> None:
        stamp = now_utc()
        assert stamp.endswith("Z")
        assert "." not in stamp
        assert len(stamp) == len("2026-01-01T00:00:00Z")
