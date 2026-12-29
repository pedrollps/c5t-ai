"""TOML round-trip tests: every hostile string becomes data, never syntax.

``sources.toml`` is written by hand, so the writer is the only thing standing
between a paper title and the file's grammar. The rule under test is simple and
absolute: whatever string goes in comes out equal, and no string can introduce a
key, a table, or a new block. ``tomllib`` is the referee — a round trip that only
the store agrees with proves nothing.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from c5t.verification.packs.paper.sources import (
    SourceExistsError,
    SourceRecord,
    SourceStore,
    sha256_bytes,
)

BS = chr(92)
TRIPLE = chr(39) * 3

#: One string per way to break out of a TOML basic string or its line.
HOSTILE_STRINGS = [
    'quote " inside',
    "back" + BS + "slash",
    "trailing " + BS,
    "new" + chr(10) + "line",
    "carriage" + chr(13) + "return",
    "tab" + chr(9) + "here",
    "a" + chr(11) + "b",  # vertical tab: a C0 control with no short escape
    "[[source]]",
    "[source]",
    'id = "hijacked"',
    "]]",
    "# not a comment",
    "=",
    '"""',
    TRIPLE,
    chr(0) + "nul",
    chr(0x1F) + "unit-separator",
    chr(0x7F) + "del",
    "unicode: ação, física, 日本語, δ/δt, emoji 🔬",
    'mixed "quotes" and ' + BS + "slashes" + BS + " and " + chr(10) + "a newline",
    "ctrl" + chr(7) + "bell" + chr(8) + "backspace" + chr(12) + "formfeed",
    "a" * 500,
]


def _record(**overrides: object) -> SourceRecord:
    kwargs: dict[str, object] = {
        "id": "arxiv:2404.03647",
        "kind": "arxiv",
        "title": "Control",
        "tex_sha256": sha256_bytes(b"tex"),
        "tex_path": "papers/arxiv_2404.03647/main.tex",
        "added_at": "2026-01-01T00:00:00Z",
        "labels": (),
    }
    kwargs.update(overrides)
    return SourceRecord(**kwargs)  # type: ignore[arg-type]


class TestHostileRoundTrip:
    @pytest.mark.parametrize("hostile", HOSTILE_STRINGS)
    def test_title_survives_a_toml_round_trip(self, tmp_path: Path, hostile: str) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(title=hostile))
        assert store.read()[0].title == hostile
        with store.path.open("rb") as handle:
            assert tomllib.load(handle)["source"][0]["title"] == hostile

    @pytest.mark.parametrize("hostile", HOSTILE_STRINGS)
    def test_id_survives_a_toml_round_trip(self, tmp_path: Path, hostile: str) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(id=hostile))
        assert store.read()[0].id == hostile
        with store.path.open("rb") as handle:
            assert tomllib.load(handle)["source"][0]["id"] == hostile

    @pytest.mark.parametrize("hostile", HOSTILE_STRINGS)
    def test_tex_path_survives_a_toml_round_trip(self, tmp_path: Path, hostile: str) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(tex_path=hostile))
        assert store.read()[0].tex_path == hostile
        with store.path.open("rb") as handle:
            assert tomllib.load(handle)["source"][0]["tex_path"] == hostile

    @pytest.mark.parametrize("hostile", HOSTILE_STRINGS)
    def test_a_label_survives_a_toml_round_trip(self, tmp_path: Path, hostile: str) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(labels=(hostile,)))
        assert store.read()[0].labels == (hostile,)


class TestNoTableInjection:
    def test_a_table_banner_in_a_title_cannot_create_a_table(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(title='x" ' + chr(10) + "[[source]]" + chr(10) + 'y = "z'))
        with store.path.open("rb") as handle:
            data = tomllib.load(handle)
        assert len(data["source"]) == 1
        assert set(data["source"][0]) == {
            "id",
            "kind",
            "title",
            "tex_sha256",
            "tex_path",
            "added_at",
            "labels",
        }

    def test_a_key_assignment_in_an_id_stays_inside_the_id(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        hijack = 'x"' + chr(10) + 'kind = "local_tex"' + chr(10) + 'y = "z'
        store.append(_record(id=hijack))
        with store.path.open("rb") as handle:
            table = tomllib.load(handle)["source"][0]
        assert table["id"] == hijack
        assert table["kind"] == "arxiv"

    def test_a_comment_injection_does_not_swallow_the_next_key(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(title="T # not a comment"))
        with store.path.open("rb") as handle:
            assert tomllib.load(handle)["source"][0]["kind"] == "arxiv"

    def test_three_quotes_cannot_open_a_multiline_string(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        hostile = '"""' + chr(10) + 'evil = "yes"'
        store.append(_record(title=hostile))
        with store.path.open("rb") as handle:
            table = tomllib.load(handle)["source"][0]
        assert table["title"] == hostile
        assert "evil" not in table

    def test_a_second_block_in_a_title_does_not_become_a_second_source(
        self, tmp_path: Path
    ) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(title='"]' + chr(10) + "[[source]]" + chr(10) + 'id = "evil"'))
        records = store.read()
        assert len(records) == 1
        assert records[0].id == "arxiv:2404.03647"


class TestExactFieldComparison:
    def test_every_field_comes_back_exactly(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        record = _record(
            id='arxiv:"2404.03647"' + chr(10) + "v2",
            title='ação "física"' + chr(9) + BS + chr(13) + chr(10) + "[source]",
            tex_path="papers/" + BS + "odd" + chr(10) + "main.tex",
            labels=('eq:"a"', "eq:" + BS + "b", "eq:" + chr(10) + "c", "λ:1"),
        )
        store.append(record)
        rebuilt = store.read()[0]
        assert rebuilt == record
        assert rebuilt.to_dict() == record.to_dict()

    def test_two_blocks_with_hostile_fields_both_survive(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        first = _record(title='a "one"', id="arxiv:1")
        second = _record(title='b "two"', id="arxiv:2")
        store.append(first)
        store.append(second)
        assert store.read() == [first, second]


class TestDuplicateIsStillRefused:
    def test_a_hostile_duplicate_id_is_refused(self, tmp_path: Path) -> None:
        store = SourceStore(tmp_path)
        store.append(_record(id='x"' + chr(10) + "y"))
        with pytest.raises(SourceExistsError):
            store.append(_record(id='x"' + chr(10) + "y"))
