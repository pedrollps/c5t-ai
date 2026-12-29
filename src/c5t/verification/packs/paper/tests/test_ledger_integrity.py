"""Ledger integrity tests: atomic writes, an exact prefix, and a tamper manifest.

"Append-only" is a claim about bytes, so these tests compare bytes. Two things
must hold at once:

* the old ledger is an exact prefix of the new one — nothing reformatted,
  nothing reordered, no line ending normalised away;
* a reader never sees a partial file, and an edit made outside the store is
  caught before it is read or appended to.

The manifest (``sources.toml.sha256``) is what makes the second check possible.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from c5t.verification.packs.paper.sources import (
    MANIFEST_SUFFIX,
    SourceExistsError,
    SourceRecord,
    SourceStore,
    SourceStoreError,
    sha256_bytes,
)

BS = chr(92)


def _record(**overrides: object) -> SourceRecord:
    kwargs: dict[str, object] = {
        "id": "arxiv:2404.03647",
        "kind": "arxiv",
        "title": "Control",
        "tex_sha256": sha256_bytes(b"tex"),
        "tex_path": "papers/arxiv_2404.03647/main.tex",
        "added_at": "2026-01-01T00:00:00Z",
        "labels": ("eq:a",),
    }
    kwargs.update(overrides)
    return SourceRecord(**kwargs)  # type: ignore[arg-type]


class TestPrefixIsByteIdentical:
    def test_the_first_append_creates_the_manifest(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        assert store.manifest_path.is_file()
        assert store.manifest_path.read_text(encoding="ascii").strip() == sha256_bytes(
            store.path.read_bytes()
        )

    def test_second_append_extends_the_exact_previous_bytes(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        before = store.path.read_bytes()
        store.append(_record(id="arxiv:2504.16074", title="Fisica"))
        after = store.path.read_bytes()
        assert after.startswith(before)
        assert len(after) > len(before)

    def test_crlf_ledger_prefix_is_preserved_byte_for_byte(self, tmp_path: Path) -> None:
        """A ledger written on Windows or by hand keeps its CRLF untranslated."""
        store = SourceStore(tmp_path)
        block = _record().to_toml_block().replace(chr(10), chr(13) + chr(10))
        store.path.write_bytes(("# header" + chr(10) + chr(10) + block).encode("utf-8"))
        store._write_manifest()
        before = store.path.read_bytes()
        store.append(_record(id="arxiv:2"))
        after = store.path.read_bytes()
        assert after.startswith(before)
        assert after.count(b"[[source]]") == 2
        assert b"\r\n" in after

    def test_a_trailing_single_newline_is_padded_not_rewritten(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        original = b"# header" + b"\n" + _record().to_toml_block().encode("utf-8")
        store.path.write_bytes(original)
        store._write_manifest()
        store.append(_record(id="arxiv:2"))
        after = store.path.read_bytes()
        assert after.startswith(original)

    def test_hostile_utf8_in_the_existing_ledger_is_preserved(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(title='ação "física"' + BS))
        before = store.path.read_bytes()
        store.append(_record(id="arxiv:2", title="日本語"))
        after = store.path.read_bytes()
        assert after.startswith(before)

    def test_the_manifest_is_updated_after_each_append(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        first = store.manifest_path.read_text(encoding="ascii").strip()
        store.append(_record(id="arxiv:2"))
        second = store.manifest_path.read_text(encoding="ascii").strip()
        assert first != second
        assert second == sha256_bytes(store.path.read_bytes())


class TestAtomicWrite:
    def test_no_temporary_files_are_left_behind(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        for index in range(5):
            store.append(_record(id=f"arxiv:{index}"))
        leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
        assert leftovers == []

    def test_the_old_ledger_survives_a_failed_replace(self, tmp_path: Path) -> None:
        """If the rename fails, the previous ledger must still be intact."""
        store = SourceStore(tmp_path)
        store.append(_record())
        before = store.path.read_bytes()

        real_replace = os.replace

        def exploding_replace(src: object, dst: object) -> None:
            raise OSError("disk full")

        os.replace = exploding_replace  # type: ignore[assignment]
        try:
            with pytest.raises(OSError, match="disk full"):
                store.append(_record(id="arxiv:2"))
        finally:
            os.replace = real_replace  # type: ignore[assignment]

        assert store.path.read_bytes() == before
        assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []

    def test_a_write_replaces_rather_than_truncates_in_place(self, tmp_path: Path) -> None:
        # Proved by inode number: os.replace gives the path a new inode, an
        # in-place rewrite would keep the same one.
        store = SourceStore(tmp_path)
        store.append(_record())
        before = store.path.stat().st_ino
        store.append(_record(id="arxiv:2"))
        assert store.path.stat().st_ino != before


class TestTamper:
    def test_a_modified_byte_in_the_ledger_is_caught_on_read(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        data = bytearray(store.path.read_bytes())
        data[data.index(b"Control")] = ord("X")
        store.path.write_bytes(bytes(data))
        with pytest.raises(SourceStoreError, match="does not match its manifest"):
            store.read()

    def test_a_modified_ledger_is_caught_on_append(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        store.path.write_bytes(store.path.read_bytes() + b"# tampered\n")
        with pytest.raises(SourceStoreError, match="does not match its manifest"):
            store.append(_record(id="arxiv:2"))

    def test_a_truncated_ledger_is_caught(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        store.path.write_bytes(store.path.read_bytes()[:-8])
        with pytest.raises(SourceStoreError, match="does not match its manifest"):
            store.read()

    def test_a_deleted_ledger_with_a_manifest_is_caught(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        store.path.unlink()
        with pytest.raises(SourceStoreError, match="ledger was deleted"):
            store.read()

    def test_a_hostile_edit_that_keeps_the_file_parsable_is_still_caught(
        self, tmp_path: Path
    ) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        text = store.path.read_text(encoding="utf-8").replace(
            'title = "Control"', 'title = "Rewritten"'
        )
        store.path.write_text(text, encoding="utf-8")
        with pytest.raises(SourceStoreError, match="does not match its manifest"):
            store.read()

    def test_removing_the_manifest_fails_closed(self, tmp_path: Path) -> None:
        # A ledger without its manifest is not "unverified"; its integrity
        # cannot be established, so reading it must fail closed.
        store = SourceStore(tmp_path)
        store.append(_record())
        store.manifest_path.unlink()
        with pytest.raises(SourceStoreError, match=r"without.*manifest"):
            store.read()


class TestManifestFile:
    def test_manifest_suffix_is_a_sha256_file(self, tmp_path: Path) -> None:
        assert MANIFEST_SUFFIX == ".sha256"
        store = SourceStore(tmp_path)
        store.append(_record())
        assert store.manifest_path.name == "sources.toml.sha256"

    def test_manifest_content_is_the_lowercase_hex_digest(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        text = store.manifest_path.read_text(encoding="ascii")
        assert text.strip() == sha256_bytes(store.path.read_bytes())
        assert text.strip() == text.strip().lower()
        assert len(text.strip()) == 64
        assert text.endswith("\n")

    def test_the_manifest_is_itself_replaced_atomically(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        first_inode = store.manifest_path.stat().st_ino
        store.append(_record(id="arxiv:2"))
        assert store.manifest_path.stat().st_ino != first_inode


class TestDuplicateStillRejected:
    def test_duplicate_id_leaves_both_the_ledger_and_the_manifest_alone(
        self, tmp_path: Path
    ) -> None:
        store = SourceStore(tmp_path)
        store.append(_record())
        before = store.path.read_bytes()
        manifest_before = store.manifest_path.read_bytes()
        with pytest.raises(SourceExistsError):
            store.append(_record(title="Other"))
        assert store.path.read_bytes() == before
        assert store.manifest_path.read_bytes() == manifest_before
