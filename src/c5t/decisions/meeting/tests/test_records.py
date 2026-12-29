"""Tests for the records a decision leaves: ADR id and text, memory items."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from c5t.decisions.meeting import __version__
from c5t.decisions.meeting.adr import adr_id, render_adr
from c5t.decisions.meeting.claims import claims
from c5t.decisions.meeting.decision import Approver, Decision, decide, sign
from c5t.decisions.meeting.envelopes import Envelope, Kind
from c5t.decisions.meeting.memory_export import memory_items
from c5t.decisions.meeting.receipts import ReceiptLog, verify
from c5t.decisions.meeting.requirements import RequirementBook

from .conftest import ROOT, challenge, consensus_meeting, meeting, propose, rebut

OS5 = '[R-OS]\nunit = "percent"\nmax = 5.0\n'
MEMORY_SRC = ROOT.parent / "memory" / "src"


def decided(choice: str = "O1", approver: Approver = Approver.OWNER, locks=("R-OS",)):
    m = consensus_meeting(external_ref="LIN-42")
    d = Decision("M1", choice, approver, "Owner", "enough margin", 1_766_448_000.0, locks=locks)
    d = decide(m, sign(d, b"k"))
    book = RequirementBook()
    book.draft("R-OS", OS5, "always (y <= 1.05)")
    for req in d.locks:
        book.lock(req, d, adr_id(45))
    return m, d, book


def test_adr_id() -> None:
    assert adr_id(45) == "ADR-0045"
    with pytest.raises(ValueError, match="start at 1"):
        adr_id(0)


def test_adr_text() -> None:
    m, d, book = decided()
    text = render_adr(45, m, d, book)
    assert text.startswith("# ADR-0045: What zeta keeps overshoot at or under 5 %?\n")
    for piece in (
        "- Status: accepted",
        "- Date: 2025-12-23",
        "- Approver: owner (Owner)",
        "- Meeting: M1, 1 of 3 rounds, CONSENSUS_READY",
        "- External ref: LIN-42",
        "- Signature: hmac-sha256 ",
        "### O1: option O1 (chosen)",
        "- Where the number comes from: judge receipt",
        "- Judge verdicts: not checked",
        "Chosen: O1 (option O1). enough margin",
        f"| R-OS | 1 | {book.get('R-OS').sha256} |",
        "1. [round 1] PROPOSE by qwen [qwen3-local] O1: option O1",
        "2. [round 1] CHALLENGE by luna [luna-local] on O1: why?",
        "4. [round 1] CONSENSUS_READY by qwen [qwen3-local]",
    ):
        assert piece in text, piece
    assert render_adr(45, m, d, book) == text


def test_adr_deferred_deadlock_and_withdrawn() -> None:
    m = meeting(receipt_lookup={"r-O1": "FAIL", "r-O2": "PASS"}.get)
    m.post(propose("qwen", "O1"))
    m.post(propose("luna", "O2"))
    c = m.post(challenge("luna", "O1"))
    m.post(rebut("qwen", c.id, withdraw=True))
    m.close()
    d = decide(m, Decision("M1", "defer", Approver.MODEL, "qwen", "wait", 0.0))
    text = render_adr(7, m, d, RequirementBook())
    assert "- Status: proposed" in text and "DEADLOCK" in text
    assert "### O1: option O1 (withdrawn)" in text and "r-O1 FAIL" in text
    assert "Deferred. wait" in text and "(withdraws)" in text
    assert "- Signature: none" in text and "Requirements locked" not in text


def test_adr_accept_fail_line() -> None:
    m = meeting(receipt_lookup={"r-O1": "FAIL"}.get)
    m.post(propose("qwen", "O1"))
    m.post(Envelope(Kind.DEADLOCK, "owner", 1, body="stop"))
    d = decide(m, Decision("M1", "O1", Approver.OWNER, "Owner", "r", 0.0, accept_fail=True))
    assert "Chosen although a cited receipt says FAIL." in render_adr(1, m, d, RequirementBook())


def test_memory_items() -> None:
    m, d, book = decided()
    items = memory_items(45, m, d, book, scope="ratio_control")
    assert [i["id"] for i in items] == ["ADR-0045", "R-OS"]
    assert all(i["status"] == "verified" and i["source"] == "decision" for i in items)
    assert items[1]["extra"]["sha256"] == book.get("R-OS").sha256
    assert items[1]["extra"]["stl"] == "always (y <= 1.05)"
    assert "Decision: O1: option O1" in items[0]["text"]


def test_memory_items_unverified_for_other_approvers() -> None:
    m, d, book = decided(approver=Approver.SYSTEM, locks=())
    (item,) = memory_items(45, m, d, book)
    assert item["status"] == "unverified" and item["source"] == "note"
    m2, d2, book2 = decided(choice="defer", locks=())
    assert "deferred" in memory_items(1, m2, d2, book2)[0]["text"]


def test_memory_items_load_in_memory_piece(monkeypatch: pytest.MonkeyPatch) -> None:
    if MEMORY_SRC.exists():
        monkeypatch.syspath_prepend(str(MEMORY_SRC))
    items_module = pytest.importorskip("c5t.memory.store.items")
    m, d, book = decided()
    for row in memory_items(45, m, d, book):
        item = items_module.MemoryItem.from_dict(row)
        assert item.to_dict() == row
    sys.modules.pop("c5t.memory.store.items", None)


def test_claims() -> None:
    m, d, book = decided()
    text = render_adr(45, m, d, book)
    (claim,) = claims(45, m, d, book, text, __version__)
    assert claim["claim_id"] == "ADR-0045/R-OS"
    assert claim["criterion_sha256"] == book.get("R-OS").sha256
    assert claim["number_origin"] == "decision:ADR-0045:owner"
    assert claim["verdict"] == "PASS" and claim["tool_version"] == __version__
    for field in ("claim", "layer", "method", "input_sha256", "toolchain_sha256", "reproduce"):
        assert claim[field]


def test_receipt_chain(tmp_path: Path) -> None:
    path = tmp_path / "r" / "receipts.jsonl"
    log = ReceiptLog(path)
    log.append({"kind": "open", "meeting": "M1"})
    log.append({"kind": "lock", "requirement": "R-OS"})
    assert verify(path) == []
    assert ReceiptLog(path).append({"kind": "adr", "adr": "ADR-0045"})["prev_sha256"] != "0" * 64
    assert verify(path) == []
    with pytest.raises(ValueError, match="receipt kind"):
        log.append({"kind": "gossip"})


def test_receipt_tampering(tmp_path: Path) -> None:
    path = tmp_path / "receipts.jsonl"
    log = ReceiptLog(path)
    for kind in ("open", "envelope", "decision"):
        log.append({"kind": kind, "meeting": "M1"})
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(lines[0] + lines[2])
    assert "prev_sha256" in verify(path)[0]
    path.write_bytes(lines[0].replace(b'"M1"', b'"M2"') + lines[1])
    assert verify(path) == [
        "line 2: prev_sha256 does not match the line before (edited, removed or reordered)"
    ]
    path.write_bytes(lines[0].replace(b":", b": ", 1))
    assert "canonical" in verify(path)[0]
    path.write_bytes(b"not json\n" + b'{"schema": "x"}\n')
    assert verify(path) == ["line 1: not JSON", "line 2: schema is not c5t.decisions.receipt.v1"]


def test_receipt_log_reads_last_line(tmp_path: Path) -> None:
    path = tmp_path / "receipts.jsonl"
    path.write_bytes(b"\n")
    assert ReceiptLog(path).append({"kind": "open"})["prev_sha256"] == "0" * 64
    raw = path.read_bytes().strip()
    path.write_bytes(raw)  # no final newline
    assert ReceiptLog(path).append({"kind": "open"})["prev_sha256"] != "0" * 64
    assert verify(path) == []
