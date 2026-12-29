"""Tests for receipts.py: receipt v2 stand-in schema and Base B claims."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.packs.writing.receipts import load_claims, load_receipts, parse_receipt
from c5t.verification.packs.writing.result import BadInputError
from c5t.verification.packs.writing.tests.conftest import FIXTURE


def receipt(**over: object) -> dict:
    base = json.loads((FIXTURE / "receipts" / "RC-TAU.json").read_text("utf-8"))
    base.update(over)
    return base


def test_parse_fixture_receipt() -> None:
    r = parse_receipt(receipt())
    assert (r.claim_id, r.layer, r.verdict, r.value, r.unit) == (
        "RC-TAU",
        "1",
        "PASS",
        "1.000",
        "s",
    )
    assert r.tool == "phys 0.1.0"
    assert r.digest.startswith("sha256:")


@pytest.mark.parametrize(
    "over",
    [
        {"schema": "c5t.receipt.v1"},
        {"verdict": "OK"},
        {"layer": "6"},
        {"value": "1,000"},
        {"hashes": {"input": "sha256:00", "criterion": "x", "toolchain": "y"}},
        {"claim_id": "has space"},
    ],
)
def test_bad_receipts_refused(over: dict) -> None:
    with pytest.raises(BadInputError):
        parse_receipt(receipt(**over), "r.json")


def test_load_folder_json_list_and_jsonl(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text(
        json.dumps([receipt(), receipt(claim_id="B")]), encoding="utf-8"
    )
    (tmp_path / "b.jsonl").write_text(json.dumps(receipt(claim_id="A")) + "\n\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    assert [r.claim_id for r in load_receipts(tmp_path)] == ["A", "B", "RC-TAU"]


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(BadInputError, match="not found"):
        load_receipts(tmp_path / "missing")
    (tmp_path / "x.json").write_text("{", encoding="utf-8")
    with pytest.raises(BadInputError, match=r"x\.json"):
        load_receipts(tmp_path)


def test_claims(tmp_path: Path) -> None:
    claims = load_claims(FIXTURE / "claims.toml")
    assert [c.claim_id for c in claims][-1] == "MSD-ENERGY"
    dup = tmp_path / "c.toml"
    dup.write_text('[[claim]]\nid="A"\ntext="t"\nlayer="1"\n' * 2, encoding="utf-8")
    with pytest.raises(BadInputError, match="twice"):
        load_claims(dup)
    bad = tmp_path / "b.toml"
    bad.write_text('[[claim]]\nid="A"\n', encoding="utf-8")
    with pytest.raises(BadInputError, match="can't read claims"):
        load_claims(bad)
