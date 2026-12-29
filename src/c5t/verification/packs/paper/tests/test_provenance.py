"""Provenance gate for candidate -> PDF -> ledger. Injected transport, no network."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pymupdf
import pytest

from c5t.verification.packs.paper.provenance import ProvenanceError, ingest_verified_pdf
from c5t.verification.packs.paper.sources import SourceStore, sha256_bytes

DOI = "10.1000/abc"
TITLE = "Wind Turbine Power"


class _Resp(io.BytesIO):
    def __init__(self, body: bytes, url: str) -> None:
        super().__init__(body)
        self._url = url

    def geturl(self) -> str:
        return self._url


def _crossref(*, title: str = TITLE, doi: str = DOI):
    body = json.dumps(
        {
            "message": {
                "DOI": doi,
                "title": [title],
                "author": [{"given": "A", "family": "B"}],
                "issued": {"date-parts": [[2020]]},
            }
        }
    ).encode()
    return lambda url, *, timeout: _Resp(body, url)


def _pdf_bytes() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "P = 1/2 rho A v^3")
    try:
        return doc.tobytes()
    finally:
        doc.close()


@pytest.fixture
def env(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    raw = _pdf_bytes()
    (src / "p.pdf").write_bytes(raw)
    return {
        "root": tmp_path / "corpus",
        "allowed_root": src,
        "pdf_file": Path("p.pdf"),
        "expected_sha256": sha256_bytes(raw),
        "candidate": {"verified": True, "doi": DOI, "title": TITLE},
        "provider": "crossref",
        "opener": _crossref(),
    }


def _ledger_empty(root: Path) -> bool:
    return not (root / "sources.toml").exists() or SourceStore(root).ids() == set()


def test_success_records_provider(env) -> None:
    record = ingest_verified_pdf(**env)
    assert record.provider == "crossref"
    assert record.kind == "local_pdf"
    again = SourceStore(env["root"]).read()
    assert [r.provider for r in again] == ["crossref"]


def test_user_supplied_pdf_still_checks_crossref(env) -> None:
    env["provider"] = "user_supplied_pdf"
    assert ingest_verified_pdf(**env).provider == "user_supplied_pdf"
    env["root"] = env["root"].parent / "c2"
    env["opener"] = _crossref(title="Other")
    with pytest.raises(ProvenanceError, match="title mismatch"):
        ingest_verified_pdf(**env)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"candidate": {"verified": False, "doi": DOI, "title": TITLE}}, "not verified"),
        ({"candidate": {"doi": DOI, "title": TITLE}}, "not verified"),
        ({"opener": _crossref(doi="10.1000/other")}, "DOI mismatch"),
        ({"opener": _crossref(title="Something Else")}, "title mismatch"),
        ({"expected_sha256": "0" * 64}, "sha256 mismatch"),
        ({"provider": None}, "provider"),
        ({"provider": "unknown"}, "provider"),
        ({"pdf_file": Path("../outside.pdf")}, "escapes"),
    ],
)
def test_rejections_leave_no_ledger(env, change, match) -> None:
    env.update(change)
    with pytest.raises(ProvenanceError, match=match):
        ingest_verified_pdf(**env)
    assert _ledger_empty(env["root"])
    assert not (env["root"] / "papers").exists()


def test_absolute_path_outside_root(env, tmp_path: Path) -> None:
    outside = tmp_path / "other.pdf"
    outside.write_bytes(_pdf_bytes())
    env["pdf_file"] = outside
    with pytest.raises(ProvenanceError, match="escapes"):
        ingest_verified_pdf(**env)
    assert _ledger_empty(env["root"])


def test_containment_escape_refused(env, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "real.pdf").write_bytes(_pdf_bytes())
    link = env["allowed_root"] / "link"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        os.symlink(outside, link, target_is_directory=True)
    env["pdf_file"] = Path("link/real.pdf")
    with pytest.raises(ProvenanceError):
        ingest_verified_pdf(**env)
    assert _ledger_empty(env["root"])
