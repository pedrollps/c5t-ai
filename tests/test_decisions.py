"""Test decisions, including migration creates decision tables."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from c5t.core import db, policy
from c5t.decisions.records import decisions, presence

HUMAN = decisions.Actor("human", "owner", "cli", "s-1")
AGENT = decisions.Actor("agent", "openmind", "mcp", "s-2")


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    connection = db.connect(tmp_path / "c5t.db")
    db.migrate(connection)
    yield connection
    connection.close()


def add_decision(conn: sqlite3.Connection, status: str = "PROPOSED") -> str:
    now = db.utc_now()
    conn.execute(
        "INSERT INTO decisions(decision_id, project,"
        " title, question, status, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("D-1", "demo", "Sample decision", "Qual opcao?", status, now, now),
    )
    return "D-1"


def add_option(conn: sqlite3.Connection, decision_id: str = "D-1") -> str:
    conn.execute(
        "INSERT INTO options(option_id, decision_id, label, summary, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        ("O-1", decision_id, "A", "Opcao A", db.utc_now()),
    )
    return "O-1"


def ready(conn: sqlite3.Connection) -> str:
    decision_id = add_decision(conn)
    add_option(conn, decision_id)
    decisions.transition(conn, decision_id, "READY", actor=HUMAN)
    return decision_id


def test_migration_creates_decision_tables(conn: sqlite3.Connection) -> None:
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {
        "decisions",
        "options",
        "assumptions",
        "evidence",
        "decision_events",
        "presence_receipts",
    } <= tables


def test_valid_transition_to_decided(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    result = decisions.transition(
        conn,
        decision_id,
        "DECIDED",
        actor=HUMAN,
        receipt_id=receipt["receipt_id"],
        reason="Escolha A",
    )
    assert result["status"] == "DECIDED"
    assert result["chosen_option_id"] == "O-1"
    assert result["rationale"] == "Escolha A"
    assert result["presence_receipt_id"] == receipt["receipt_id"]
    events = list(
        conn.execute(
            "SELECT from_status, to_status, actor_kind, actor_id, source, session_id"
            " FROM decision_events ORDER BY event_id"
        )
    )
    assert [(row[0], row[1], row[2], row[3], row[4], row[5]) for row in events] == [
        ("PROPOSED", "READY", "human", "owner", "cli", "s-1"),
        ("READY", "DECIDED", "human", "owner", "cli", "s-1"),
    ]


def test_direct_decided_is_rejected(conn: sqlite3.Connection) -> None:
    decision_id = add_decision(conn)
    add_option(conn, decision_id)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    with pytest.raises(decisions.DecisionTransitionError):
        decisions.transition(
            conn,
            decision_id,
            "DECIDED",
            actor=HUMAN,
            receipt_id=receipt["receipt_id"],
            reason="pular etapa",
        )
    assert decisions.get_decision(conn, decision_id)["status"] == "PROPOSED"


def test_decided_requires_presence(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    with pytest.raises(decisions.DecisionPresenceError):
        decisions.transition(conn, decision_id, "DECIDED", actor=HUMAN, reason="sem recibo")


def test_decided_requires_rationale(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    with pytest.raises(decisions.DecisionTransitionError):
        decisions.transition(
            conn,
            decision_id,
            "DECIDED",
            actor=HUMAN,
            receipt_id=receipt["receipt_id"],
            reason="   ",
        )


def test_decided_requires_operator(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    with pytest.raises(decisions.DecisionPermissionError):
        decisions.transition(
            conn,
            decision_id,
            "DECIDED",
            actor=AGENT,
            receipt_id=receipt["receipt_id"],
            reason="agente tentando decidir",
        )


def test_receipt_forgery_is_rejected(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    with pytest.raises(decisions.DecisionPresenceError):
        decisions.transition(
            conn,
            decision_id,
            "DECIDED",
            actor=HUMAN,
            receipt_id="PR-forged",
            reason="recibo falso",
        )


def test_receipt_reuse_is_rejected(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    decisions.transition(
        conn,
        decision_id,
        "DECIDED",
        actor=HUMAN,
        receipt_id=receipt["receipt_id"],
        reason="primeira",
    )
    conn.execute(
        "INSERT INTO decisions(decision_id, project,"
        " title, question, status, created_at, updated_at)"
        " VALUES ('D-2', 'demo', 'Outra', 'Pergunta', 'READY', ?, ?)",
        (db.utc_now(), db.utc_now()),
    )
    conn.execute(
        "INSERT INTO options(option_id, decision_id, label, summary, created_at)"
        " VALUES ('O-2', 'D-2', 'B', 'Opcao B', ?)",
        (db.utc_now(),),
    )
    with pytest.raises(decisions.DecisionPresenceError):
        decisions.transition(
            conn,
            "D-2",
            "DECIDED",
            actor=HUMAN,
            receipt_id=receipt["receipt_id"],
            reason="reuso",
        )


def test_receipt_expiry_is_rejected(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner", ttl_s=-1)
    with pytest.raises(decisions.DecisionPresenceError):
        decisions.transition(
            conn,
            decision_id,
            "DECIDED",
            actor=HUMAN,
            receipt_id=receipt["receipt_id"],
            reason="expirado",
        )


def test_receipt_hash_mismatch_is_rejected(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    conn.execute(
        "INSERT INTO assumptions(assumption_id, decision_id, name, value, unit, source,"
        " confidence, created_at, updated_at)"
        " VALUES ('A-2', ?, 'mudou', '1', 'm', 'teste', 'ESTIMATED', ?, ?)",
        (decision_id, db.utc_now(), db.utc_now()),
    )
    with pytest.raises(decisions.DecisionPresenceError):
        decisions.transition(
            conn,
            decision_id,
            "DECIDED",
            actor=HUMAN,
            receipt_id=receipt["receipt_id"],
            reason="hash mudou",
        )


def test_receipt_actor_mismatch_is_rejected(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="outra-pessoa")
    with pytest.raises(decisions.DecisionPresenceError):
        decisions.transition(
            conn,
            decision_id,
            "DECIDED",
            actor=HUMAN,
            receipt_id=receipt["receipt_id"],
            reason="ator divergente",
        )


def test_superseded_is_allowed(conn: sqlite3.Connection) -> None:
    decision_id = add_decision(conn)
    result = decisions.transition(conn, decision_id, "SUPERSEDED", actor=HUMAN)
    assert result["status"] == "SUPERSEDED"


def test_missing_decision(conn: sqlite3.Connection) -> None:
    with pytest.raises(decisions.DecisionNotFound):
        decisions.transition(conn, "missing", "READY", actor=HUMAN)


def test_unknown_target(conn: sqlite3.Connection) -> None:
    decision_id = add_decision(conn)
    with pytest.raises(decisions.DecisionTransitionError):
        decisions.transition(conn, decision_id, "DONE", actor=HUMAN)


def test_invalid_actor(conn: sqlite3.Connection) -> None:
    decision_id = add_decision(conn)
    with pytest.raises(decisions.DecisionPermissionError):
        decisions.transition(conn, decision_id, "READY", actor=decisions.Actor("robot", "x"))


def test_option_missing_for_receipt(conn: sqlite3.Connection) -> None:
    decision_id = add_decision(conn)
    with pytest.raises(ValueError):
        presence.issue_receipt(conn, decision_id, "missing-option", actor_id="owner")


def test_decision_hash_missing_decision(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError):
        presence.decision_hash(conn, "missing", "O-1", "owner")


def test_presence_receipt_is_immutable(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE presence_receipts SET decision_hash = 'tampered' WHERE receipt_id = ?",
            (receipt["receipt_id"],),
        )


def test_decided_decision_is_immutable(conn: sqlite3.Connection) -> None:
    decision_id = ready(conn)
    receipt = presence.issue_receipt(conn, decision_id, "O-1", actor_id="owner")
    decisions.transition(
        conn,
        decision_id,
        "DECIDED",
        actor=HUMAN,
        receipt_id=receipt["receipt_id"],
        reason="ok",
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE decisions SET title = 'tampered' WHERE decision_id = ?", (decision_id,)
        )


def test_decision_events_are_append_only(conn: sqlite3.Connection) -> None:
    decision_id = add_decision(conn)
    decisions.transition(conn, decision_id, "READY", actor=HUMAN)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE decision_events SET reason = 'tampered'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM decision_events")


def test_computed_evidence_requires_run_id(conn: sqlite3.Connection) -> None:
    decision_id = add_decision(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO evidence(evidence_id, decision_id, kind, summary, created_at)"
            " VALUES ('E-1', ?, 'COMPUTED', 'sem run', ?)",
            (decision_id, db.utc_now()),
        )


def test_operator_id_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_OPERATOR_ID", "ana")
    assert policy.operator_id() == "ana"
