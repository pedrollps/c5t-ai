"""Tests for the decisions command line: ADRs, locked requirements, signatures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from c5t.decisions.meeting.cli import main
from c5t.decisions.meeting.decision import Approver, Decision
from c5t.decisions.meeting.errors import DecisionsError
from c5t.decisions.meeting.store import Store

from .conftest import ZETA


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, object]:
    code = main([*args])
    out, err = capsys.readouterr()
    if code == 2:
        return code, json.loads(err)
    try:
        return code, json.loads(out)
    except ValueError:
        return code, out


@pytest.fixture
def root(tmp_path: Path) -> str:
    return str(tmp_path / "state")


def open_zeta(capsys, root: str) -> None:
    code, status = run(
        capsys,
        "--root",
        root,
        "open",
        "--id",
        "M1",
        "--question",
        "What zeta keeps the step overshoot at or under 5 %?",
        "--seats",
        str(ZETA / "seats.json"),
        "--requirement",
        "R-OS",
        "--external-ref",
        "LIN-42",
    )
    assert code == 0 and status["phase"] == "OPEN"


def cli(capsys, root: str, *args: str) -> tuple[int, Any]:
    return run(capsys, "--root", root, *args)


@pytest.fixture
def decided(capsys, root: str, monkeypatch) -> str:
    """The zeta meeting run through the command line up to the owner's signed decision."""
    open_zeta(capsys, root)
    code, out = cli(capsys, root, "draft", "R-OS", "--criterion-file", str(ZETA / "R-OS.toml"))
    assert code == 0 and out["status"] == "DRAFT"
    index = str(ZETA / "receipt-index.json")
    envelopes = str(ZETA / "envelopes.json")
    code, out = cli(capsys, root, "post", "M1", envelopes, "--receipt-index", index)
    assert code == 0 and out["phase"] == "CONSENSUS_READY" and len(out["posted"]) == 12
    code, again = cli(capsys, root, "post", "M1", envelopes)
    assert code == 2 and "CONSENSUS_READY" in again["error"]
    monkeypatch.setenv("C5T_DECISION_KEY", "typed-at-merge")
    code, out = cli(
        capsys, root, "decide", "M1", "--choice", "O2", "--name", "Owner",
        "--reason", "Keeps margin under 5 %.", "--adr-number", "45",
        "--lock", "R-OS", "--key-env", "C5T_DECISION_KEY",
    )  # fmt: skip
    assert code == 0 and out["adr"] == "ADR-0045" and out["accepted"]
    return out["path"]


def test_adr_from_the_command_line(capsys, root: str, decided: str) -> None:
    code, text = cli(capsys, root, "adr", "M1")
    assert code == 0 and text == Path(decided).read_text("utf-8")
    assert "### O2: zeta = 0.72 (overshoot 3.84 %) (chosen)" in text
    assert "rcpt-zeta-o1 FAIL" in text and "Helper [cloud-helper]" in text


def test_locked_requirement_check(capsys, root: str, decided: str) -> None:
    code, out = cli(capsys, root, "check", "R-OS", "--criterion-file", str(ZETA / "R-OS.toml"))
    assert code == 0 and out["status"] == "PASS"
    tampered = str(ZETA / "R-OS-tampered.toml")
    code, out = cli(capsys, root, "check", "R-OS", "--criterion-file", tampered)
    assert code == 1 and out["blocking"]
    code, out = cli(capsys, root, "draft", "R-OS", "--criterion-file", tampered)
    assert code == 2 and "LOCKED" in out["error"]


def test_export_and_claims(capsys, root: str, decided: str, tmp_path: Path) -> None:
    items = tmp_path / "items.json"
    code, out = cli(capsys, root, "export-memory", "M1", "--out", str(items), "--scope", "x")
    assert code == 0 and out["written"] == 2
    assert json.loads(items.read_text("utf-8"))["items"][0]["id"] == "ADR-0045"
    code, out = cli(capsys, root, "claims", "M1")
    assert code == 0 and out["claims"][0]["claim_id"] == "ADR-0045/R-OS"


def test_verify_signature_and_receipts(capsys, root: str, decided: str, monkeypatch) -> None:
    args = ("verify", "--meeting", "M1", "--key-env", "C5T_DECISION_KEY")
    code, out = cli(capsys, root, *args)
    assert code == 0 and out["ok"] and out["signature_ok"]
    monkeypatch.setenv("C5T_DECISION_KEY", "forged")
    code, out = cli(capsys, root, *args)
    assert code == 1 and not out["signature_ok"]
    lines = (Path(root) / "receipts.jsonl").read_text("utf-8").splitlines()
    kinds = [json.loads(line)["kind"] for line in lines]
    assert kinds == ["open", "draft", *["envelope"] * 12, "decision", "lock", "adr"]


def test_close_status_and_decide_twice(capsys, root: str, tmp_path: Path) -> None:
    open_zeta(capsys, root)
    code, out = run(capsys, "--root", root, "status", "M1")
    assert code == 0 and out["waiting_for"] == ["luna", "qwen"]
    assert out["question"]  # the ui decision screen shows it
    code, out = run(capsys, "--root", root, "close", "M1", "--reason", "The owner stopped it")
    assert code == 0 and out["phase"] == "DEADLOCK"
    code, out = run(
        capsys,
        "--root",
        root,
        "decide",
        "M1",
        "--choice",
        "defer",
        "--name",
        "Owner",
        "--reason",
        "needs a gain-error run",
        "--adr-number",
        "46",
    )
    assert code == 0 and not out["accepted"]
    code, out = run(
        capsys,
        "--root",
        root,
        "decide",
        "M1",
        "--choice",
        "defer",
        "--name",
        "Owner",
        "--reason",
        "again",
        "--adr-number",
        "47",
    )
    assert code == 2 and "DECIDED" in out["error"]
    code, out = run(capsys, "--root", root, "verify")
    assert code == 0 and out["ok"]
    kinds = [
        json.loads(x)["kind"] for x in (Path(root) / "receipts.jsonl").read_text("utf-8").split()
    ]
    assert kinds == ["open", "deadlock", "decision", "adr"]


def test_post_single_envelope_and_idempotent_resend(capsys, root: str, tmp_path: Path) -> None:
    open_zeta(capsys, root)
    note = tmp_path / "note.json"
    note.write_text(
        json.dumps(
            {"kind": "NOTE", "seat": "owner", "round": 1, "body": "hi", "idempotency_key": "n1"}
        )
    )
    code, out = run(capsys, "--root", root, "post", "M1", str(note))
    assert code == 0 and len(out["posted"]) == 1
    code, out2 = run(capsys, "--root", root, "post", "M1", str(note))
    assert code == 0 and out2["posted"] == out["posted"]
    lines = (Path(root) / "receipts.jsonl").read_text("utf-8").splitlines()
    assert len(lines) == 2


def test_errors_exit_2(capsys, root: str, tmp_path: Path, monkeypatch) -> None:
    code, out = run(capsys, "--root", root, "status", "M9")
    assert code == 2 and "not found" in out["error"]
    open_zeta(capsys, root)
    code, out = run(
        capsys,
        "--root",
        root,
        "open",
        "--id",
        "M1",
        "--question",
        "q",
        "--seats",
        str(ZETA / "seats.json"),
    )
    assert code == 2 and "already exists" in out["error"]
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    code, out = run(capsys, "--root", root, "post", "M1", str(bad))
    assert code == 2 and "not JSON" in out["error"]
    monkeypatch.delenv("EMPTY_KEY", raising=False)
    code, out = run(capsys, "--root", root, "close", "M1")
    code, out = run(
        capsys,
        "--root",
        root,
        "decide",
        "M1",
        "--choice",
        "defer",
        "--name",
        "P",
        "--reason",
        "r",
        "--adr-number",
        "1",
        "--key-env",
        "EMPTY_KEY",
    )
    assert code == 2 and "EMPTY_KEY is empty" in out["error"]
    code, out = run(capsys, "--root", root, "verify", "--meeting", "M1")
    assert code == 2


def test_verify_finds_broken_chain(capsys, root: str) -> None:
    open_zeta(capsys, root)
    run(capsys, "--root", root, "close", "M1")
    path = Path(root) / "receipts.jsonl"
    lines = path.read_text("utf-8").splitlines()
    path.write_text(lines[1] + "\n")
    code, out = run(capsys, "--root", root, "verify")
    assert code == 1 and not out["ok"]


def test_adr_file_conflict(capsys, root: str) -> None:
    open_zeta(capsys, root)
    run(capsys, "--root", root, "close", "M1")
    adr = Path(root) / "adr" / "ADR-0001.md"
    adr.parent.mkdir(parents=True)
    adr.write_text("someone else's record")
    code, out = run(
        capsys,
        "--root",
        root,
        "decide",
        "M1",
        "--choice",
        "defer",
        "--name",
        "P",
        "--reason",
        "r",
        "--adr-number",
        "1",
    )
    assert code == 2 and "already exists" in out["error"]
    code, out = run(capsys, "--root", root, "status", "M1")
    assert out["phase"] == "DEADLOCK"  # nothing was saved


def test_store_refuses_a_second_decision(tmp_path: Path) -> None:
    store = Store(tmp_path)
    d = Decision("M1", "defer", Approver.OWNER, "Owner", "r", 0.0)
    store.save_decision(d, 1)
    with pytest.raises(DecisionsError, match="already decided"):
        store.save_decision(d, 2)


def relock_meeting(capsys, root: str, tmp_path: Path, meeting_id: str) -> None:
    seats = str(ZETA / "seats.json")
    cli(capsys, root, "open", "--id", meeting_id, "--question", "Raise the limit?",
        "--seats", seats, "--requirement", "R-OS")  # fmt: skip
    cli(capsys, root, "close", meeting_id, "--reason", "The owner decides alone")


def test_relock_through_a_new_decision(capsys, root: str, decided: str, tmp_path: Path) -> None:
    relock_meeting(capsys, root, tmp_path, "M2")
    tampered = str(ZETA / "R-OS-tampered.toml")
    base = ("decide", "M2", "--choice", "defer", "--name", "Owner", "--reason", "r")
    code, out = cli(capsys, root, *base, "--adr-number", "46", "--new-text", "R-OS")
    assert code == 2 and "REQ=FILE" in out["error"]
    code, out = cli(capsys, root, *base, "--adr-number", "46", "--new-text", f"R-X={tampered}")
    assert code == 2 and "does not lock" in out["error"]
    code, out = cli(capsys, root, "check", "R-OS", "--criterion-file", tampered)
    assert code == 1


def test_relock_with_owners_choice(capsys, root: str, decided: str, tmp_path: Path) -> None:
    seats = str(ZETA / "seats.json")
    cli(capsys, root, "open", "--id", "M3", "--question", "Raise the limit to 8 %?",
        "--seats", seats, "--requirement", "R-OS")  # fmt: skip
    envelopes = [
        {
            "kind": "PROPOSE",
            "seat": "qwen",
            "round": 1,
            "option": {
                "id": "A",
                "title": "8 %",
                "why": "belt wear",
                "cost": "more overshoot",
                "number_origin": "receipt",
                "evidence": [{"kind": "receipt", "ref": "r8"}],
            },
        },
    ]
    path = tmp_path / "m3.json"
    path.write_text(json.dumps(envelopes))
    cli(capsys, root, "post", "M3", str(path))
    cli(capsys, root, "close", "M3")
    tampered = str(ZETA / "R-OS-tampered.toml")
    code, out = cli(
        capsys, root, "decide", "M3", "--choice", "A", "--name", "Owner", "--reason", "wear",
        "--adr-number", "47", "--lock", "R-OS", "--new-text", f"R-OS={tampered}",
    )  # fmt: skip
    assert code == 0, out
    code, out = cli(capsys, root, "check", "R-OS", "--criterion-file", tampered)
    assert code == 0 and "revision 2" in out["reason"]
