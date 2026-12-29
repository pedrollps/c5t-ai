"""Tests for annex.py: rows from receipts, worst result, CSV and TeX bytes."""

from __future__ import annotations

import dataclasses
import random

import pytest

from c5t.verification.packs.writing.annex import build_rows, render_csv, render_tex
from c5t.verification.packs.writing.hashing import sha256_text
from c5t.verification.packs.writing.receipts import Claim, load_claims, load_receipts
from c5t.verification.packs.writing.result import BadInputError
from c5t.verification.packs.writing.style import load_style
from c5t.verification.packs.writing.tests.conftest import FIXTURE

STYLE = load_style("builtin:standin")


def fixture_rows():
    return build_rows(load_claims(FIXTURE / "claims.toml"), load_receipts(FIXTURE / "receipts"))


def test_rows_and_hypothesis() -> None:
    rows = fixture_rows()
    assert [r.result for r in rows] == ["PASS"] * 6 + ["HYPOTHESIS"]
    assert rows[-1].hash == ""
    assert rows[0].method == "units and closed form (phys 0.1.0)"


def test_worst_receipt_wins() -> None:
    receipts = load_receipts(FIXTURE / "receipts")
    extra = dataclasses.replace(receipts[0], verdict="INDETERMINATE", digest="sha256:zz")
    rows = build_rows(load_claims(FIXTURE / "claims.toml"), [*receipts, extra])
    row = next(r for r in rows if r.claim_id == receipts[0].claim_id)
    assert row.result == "INDETERMINATE"


def test_refusals() -> None:
    receipts = load_receipts(FIXTURE / "receipts")
    with pytest.raises(BadInputError, match="not in Base B"):
        build_rows([Claim("X", "x", "1")], receipts)
    tau = [r for r in receipts if r.claim_id == "RC-TAU"]
    with pytest.raises(BadInputError, match="layer"):
        build_rows([Claim("RC-TAU", "t", "2")], tau)
    other_text = [dataclasses.replace(tau[0], claim="different")]
    with pytest.raises(BadInputError, match="text differs"):
        build_rows([Claim("RC-TAU", "t", "1")], other_text)


def test_same_bytes_whatever_the_order() -> None:
    claims = load_claims(FIXTURE / "claims.toml")
    receipts = load_receipts(FIXTURE / "receipts")
    shuffled = receipts[:]
    random.Random(4).shuffle(shuffled)  # noqa: S311 - order only, not security
    first = render_tex(build_rows(claims, receipts), STYLE.annex)
    second = render_tex(build_rows(claims, shuffled), STYLE.annex)
    assert sha256_text(first) == sha256_text(second)


def test_csv_headers_portuguese_words_english() -> None:
    text = render_csv(fixture_rows(), STYLE.annex)
    lines = text.splitlines()
    assert lines[0] == "ID,Afirmação,Camada,Método,Resultado,Limite,Hash"
    assert ",PASS," in lines[1]
    assert lines[-1].startswith("MSD-ENERGY,") and ",HYPOTHESIS," in lines[-1]
    assert len(lines[1].rsplit(",", 1)[1]) == 64


def test_tex_caption_and_cells() -> None:
    tex = render_tex(fixture_rows(), STYLE.annex)
    assert "\\caption*{Anexo A}\\\\" in tex
    assert "72.9 \\%" in tex
    assert "\\texttt{MSD-ENERGY} & With c = 0" in tex
    titled = dataclasses.replace(STYLE.annex, title="Anexo A", font_size="", column_sep="")
    assert render_tex(fixture_rows(), titled).count("Anexo A") == 3
