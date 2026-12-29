"""Physics KAT manifest: deterministic, no network, nothing patched."""

from __future__ import annotations

import ast
import copy
from pathlib import Path

import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import (
    PENDING_KAT_SOURCES,
    PHYS_KATS,
    check_energy_balance,
    check_kat_manifest,
    check_mms_heat_source,
)

NAN = float("nan")
MMS, ENERGY = "doi:10.2514/2.457", "doi:10.1007/3-540-30666-8"
LEDGER = {MMS: 3, ENERGY: 5}  # test fixture, not evidence that these pages were checked


def _one(**kw):
    entry = copy.deepcopy(PHYS_KATS[0])
    entry.update(kw)
    return check_kat_manifest([entry], LEDGER)


def test_shipped_manifest_passes_and_is_cited():
    result = check_kat_manifest(list(PHYS_KATS), LEDGER)
    assert result.status is Status.PASS
    assert [k["source"]["id"] for k in PHYS_KATS] == [MMS[4:], ENERGY[4:]]
    assert len(PHYS_KATS) == 2
    assert len(PENDING_KAT_SOURCES) == 3
    for kat in PHYS_KATS:
        assert kat["source"]["id"] and kat["rtol"] > 0 and kat["atol"] > 0


def test_expected_values_replay_through_exact_checks():
    k = {e["benchmark_id"]: e for e in PHYS_KATS}
    tol = lambda e: {"rtol": e["rtol"], "atol": e["atol"]}  # noqa: E731
    e = k["phys.mms.heat_source.1"]
    i = e["inputs"]
    mms = check_mms_heat_source(
        solution=i["solution"], source=repr(e["expected"]), alpha=i["alpha"],
        points=[i["point"]], **tol(e),
    )  # fmt: skip
    assert mms.status is Status.PASS
    e = k["phys.energy.oscillator.1"]
    energy = check_energy_balance(**e["inputs"], final=e["expected"], **tol(e))
    assert energy.status is Status.PASS


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: e.pop("unit"),
        lambda e: e.update(unit="not_a_unit"),
        lambda e: e.pop("source"),
        lambda e: e.update(source={"kind": "doi", "id": "10.1/x"}),
        lambda e: e.pop("rtol"),
        lambda e: e.pop("atol"),
        lambda e: e.update(rtol=True),
        lambda e: e.update(actual=True),
        lambda e: e.update(actual=NAN),
        lambda e: e.update(expected=NAN),
        lambda e: e.update(actual=5.0),  # outside domain
        lambda e: e.pop("domain"),
        lambda e: e.update(domain={"min": 1.0, "max": -1.0}),
        lambda e: e.pop("assumptions"),
        lambda e: e.update(assumptions=[]),
        lambda e: e.update(rtol=0.0, atol=0.0),
    ],
)
def test_invalid_entry_is_indeterminate(mutate):
    entry = copy.deepcopy(PHYS_KATS[0])
    mutate(entry)
    assert check_kat_manifest([entry], LEDGER).status is Status.INDETERMINATE


def test_tolerance_mismatch_never_passes():
    result = _one(actual=0.17)
    assert result.status is Status.FAIL


@pytest.mark.parametrize("bad", [None, [], "x", [1], [PHYS_KATS[0], PHYS_KATS[0]]])
def test_bad_manifest_is_indeterminate(bad):
    assert check_kat_manifest(bad, LEDGER).status is Status.INDETERMINATE


@pytest.mark.parametrize(
    "ledger",
    [
        None,
        {},
        [MMS, ENERGY],
        {MMS[4:]: 3, ENERGY[4:]: 5},  # bare DOI is not a ledger id
        {MMS: 4, ENERGY: 6},
        {MMS: "3", ENERGY: "unverified"},
        {MMS: 3.0, ENERGY: None},
    ],
)
def test_unlinked_source_is_indeterminate(ledger):
    result = check_kat_manifest(list(PHYS_KATS), ledger)
    assert result.status is Status.INDETERMINATE
    assert {r["status"] for r in result.evidence["entries"]} == {"INDETERMINATE"}


def test_unlinked_source_hides_neither_pass_nor_fail():
    entry = copy.deepcopy(PHYS_KATS[0])
    entry["actual"] = 0.17
    assert check_kat_manifest([entry]).status is Status.INDETERMINATE


def test_bool_is_not_page_one():
    entry = copy.deepcopy(PHYS_KATS[0])
    entry["source"]["page"] = 1
    assert check_kat_manifest([entry], {MMS: True}).status is Status.INDETERMINATE


def test_local_pdf_uses_its_own_id_and_arxiv_needs_no_ledger():
    entry = copy.deepcopy(PHYS_KATS[0])
    entry["source"].update(kind="local_pdf", id="pdf:book")
    assert check_kat_manifest([entry], {"pdf:book": 3}).status is Status.PASS
    assert check_kat_manifest([entry], LEDGER).status is Status.INDETERMINATE
    entry["source"].update(kind="arxiv", id="2404.03647v2")
    assert check_kat_manifest([entry]).status is Status.PASS


def test_pending_sources_stay_unverified_and_unshipped():
    shipped = {k["benchmark_id"] for k in PHYS_KATS}
    assert {p["benchmark_id"] for p in PENDING_KAT_SOURCES} == {
        "phys.msd.undamped.1",
        "phys.heat.mode.1",
        "phys.rc.charge.1",
    }
    for pending in PENDING_KAT_SOURCES:
        assert pending["benchmark_id"] not in shipped
        assert pending["source"]["page"] == "unverified"
        entry = copy.deepcopy(PHYS_KATS[0])
        entry["source"] = {**pending["source"], "equation": "x"}
        ledger = {pending["source"]["id"]: 1}
        assert check_kat_manifest([entry], ledger).status is Status.INDETERMINATE


def test_phys_does_not_import_paper():
    sources = list(Path(__file__).parents[1].rglob("*.py"))
    assert sources
    for path in sources:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert not any(
                n == "c5t.verification.packs.paper" or n.startswith("c5t.verification.packs.paper.")
                for n in names
            ), path


@pytest.mark.parametrize("ledger", [None, LEDGER])
def test_result_json_is_deterministic(ledger):
    first = check_kat_manifest(list(PHYS_KATS), ledger).to_json()
    reordered = None if ledger is None else dict(reversed(list(ledger.items())))
    assert check_kat_manifest(copy.deepcopy(list(PHYS_KATS)), reordered).to_json() == first
