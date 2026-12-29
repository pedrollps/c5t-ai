"""Tests for requirements: drafts change freely, locked ones only by the owner's decision."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.decisions.meeting.decision import Approver, Decision
from c5t.decisions.meeting.errors import RequirementError
from c5t.decisions.meeting.requirements import (
    ReqStatus,
    Requirement,
    RequirementBook,
    content_sha256,
)

OS5 = '[R-OS]\nunit = "percent"\nmax = 5.0\n'
OS8 = '[R-OS]\nunit = "percent"\nmax = 8.0\n'
STL = "always[0,2] (ratio - ratio_ref <= 0.05 * ratio_ref)"


def owner(*locks: str) -> Decision:
    return Decision("M1", "O2", Approver.OWNER, "Owner", "margin", 0.0, locks=locks)


def locked_book() -> RequirementBook:
    book = RequirementBook()
    book.draft("R-OS", OS5, STL)
    book.lock("R-OS", owner("R-OS"), "ADR-0045")
    return book


def test_draft_changes_without_decision() -> None:
    book = RequirementBook()
    first = book.draft("R-OS", OS5)
    assert first.status is ReqStatus.DRAFT and first.revision == 1
    assert book.draft("R-OS", OS5) is first
    second = book.draft("R-OS", OS8)
    assert second.revision == 2 and second.history[0]["sha256"] == first.sha256


def test_locked_does_not_change_without_decision() -> None:
    book = locked_book()
    req = book.get("R-OS")
    assert req.status is ReqStatus.LOCKED and req.locked_by == "ADR-0045"
    assert req.locked_sha256 == req.sha256
    with pytest.raises(RequirementError, match="LOCKED: changing it takes a decision"):
        book.draft("R-OS", OS8)
    with pytest.raises(RequirementError, match="already LOCKED"):
        book.lock("R-OS", owner("R-OS"), "ADR-0046")


@pytest.mark.parametrize(
    "decision",
    [
        owner(),
        Decision("M1", "O2", Approver.MODEL, "qwen", "r", 0.0, locks=("R-OS",)),
        Decision("M1", "defer", Approver.OWNER, "Owner", "r", 0.0, locks=("R-OS",)),
    ],
)
def test_lock_needs_owners_decision_naming_it(decision: Decision) -> None:
    book = RequirementBook()
    book.draft("R-OS", OS5)
    with pytest.raises(RequirementError, match="needs the owner's decision"):
        book.lock("R-OS", decision, "ADR-0045")


def test_check_draft_and_locked() -> None:
    book = RequirementBook()
    book.draft("R-OS", OS5, STL)
    assert book.check("R-OS", OS5, STL).to_dict()["status"] == "PASS"
    drift = book.check("R-OS", OS8, STL)
    assert drift.status == "FAIL" and not drift.blocking
    book.lock("R-OS", owner("R-OS"), "ADR-0045")
    ok = book.check("R-OS", OS5.replace("\n", "\r\n"), STL)
    assert ok.status == "PASS" and not ok.blocking
    bad = book.check("R-OS", OS8, STL)
    assert bad.status == "FAIL" and bad.blocking and "ADR-0045" in bad.reason
    assert book.check("R-OS", OS5, "").blocking


def test_worktree_copy_never_changes_the_verdict() -> None:
    book = locked_book()
    book.check("R-OS", OS8, STL)
    assert book.effective("R-OS").criterion == OS5


def test_tampered_book_is_caught() -> None:
    book = locked_book()
    req = book.get("R-OS")
    book.items["R-OS"] = Requirement.from_dict({**req.to_dict(), "criterion": OS8})
    assert book.check("R-OS", OS8, STL).blocking


def test_relock_keeps_history() -> None:
    book = locked_book()
    with pytest.raises(RequirementError, match="needs the owner's decision"):
        book.relock("R-OS", OS8, STL, owner(), "ADR-0050")
    new = book.relock("R-OS", OS8, STL, owner("R-OS"), "ADR-0050")
    assert new.revision == 2 and new.locked_by == "ADR-0050"
    assert new.history[0]["criterion"] == OS5 and new.history[0]["locked_by"] == "ADR-0045"
    assert book.check("R-OS", OS8, STL).status == "PASS"
    book.draft("R-DAMP", "[R-DAMP]\nzeta_min = 0.7\n")
    with pytest.raises(RequirementError, match="is a DRAFT"):
        book.relock("R-DAMP", OS8, "", owner("R-DAMP"), "ADR-0050")


@pytest.mark.parametrize(
    ("req_id", "text", "match"),
    [
        ("R OS", OS5, "bad requirement id"),
        ("R-OS", "max = ", "not valid TOML"),
        ("R-OS", "", "empty criterion"),
    ],
)
def test_requirement_text_rules(req_id: str, text: str, match: str) -> None:
    with pytest.raises(RequirementError, match=match):
        Requirement(req_id, text)


def test_get_unknown_and_bad_status() -> None:
    with pytest.raises(RequirementError, match="no requirement"):
        RequirementBook().get("R-X")
    with pytest.raises(RequirementError, match="unknown status"):
        Requirement.from_dict({"id": "R-OS", "criterion": OS5, "status": "FROZEN"})


def test_save_and_load(tmp_path: Path) -> None:
    path = tmp_path / "state" / "requirements.json"
    assert RequirementBook.load(path).items == {}
    book = locked_book()
    book.save(path)
    again = RequirementBook.load(path)
    assert again.to_dict() == book.to_dict()
    path.write_text('{"schema": "other"}', encoding="utf-8")
    with pytest.raises(RequirementError, match="not a c5t requirements book"):
        RequirementBook.load(path)


def test_content_hash_ignores_line_ends_and_edges() -> None:
    assert content_sha256(OS5) == content_sha256("\r\n" + OS5.replace("\n", "\r\n"))
    assert content_sha256(OS5, STL) != content_sha256(OS5)
