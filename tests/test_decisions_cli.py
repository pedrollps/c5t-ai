"""B10: ``c5t decision`` show / ready / assume / reevaluate / decide on FX-2ND."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from _fx2nd import DECISION_ID, OPTION_A, seed

from c5t.core import db
from c5t.decisions.records import decisions, decisions_cli, presence
from c5t.verification.loop import cli, merge

HUMAN = decisions.Actor("human", "owner", "test")


@pytest.fixture
def conn(migrated_db: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    monkeypatch.setenv("C5T_DB", str(migrated_db))
    monkeypatch.setenv("C5T_OPERATOR_ID", "owner")
    for marker in merge.AGENT_ENV_MARKERS:  # these tests play the human operator
        monkeypatch.delenv(marker, raising=False)
    connection = db.connect(migrated_db)
    seed(connection)
    yield connection
    connection.close()


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, object, str]:
    code = cli.main(["decision", *argv])
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if code == 0 else None, captured.err


def _ready(conn: sqlite3.Connection) -> str:
    decisions.transition(conn, DECISION_ID, "READY", actor=HUMAN)
    return presence.issue_receipt(conn, DECISION_ID, OPTION_A, actor_id="owner")["receipt_id"]


def _decide(capsys: pytest.CaptureFixture[str], receipt: str, *extra: str) -> tuple[int, str]:
    argv = ["decide", "--id", DECISION_ID, "--receipt", receipt, *extra]
    if "--rationale" not in extra:
        argv += ["--rationale", "coefficient matching hits wn and zeta exactly"]
    code, _out, err = _run(capsys, *argv)
    return code, err


def _decided(conn: sqlite3.Connection) -> None:
    decisions.transition(conn, DECISION_ID, "READY", actor=HUMAN)
    receipt = presence.issue_receipt(conn, DECISION_ID, OPTION_A, actor_id="owner")
    decisions.transition(
        conn, DECISION_ID, "DECIDED", actor=HUMAN, receipt_id=receipt["receipt_id"], reason="ok"
    )


def test_full_cycle_proposed_ready_decided(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _run(capsys, "ready", "--id", DECISION_ID, "--reason", "gains derived")
    assert code == 0 and out["status"] == "READY"  # type: ignore[index]
    receipt = presence.issue_receipt(conn, DECISION_ID, OPTION_A, actor_id="owner")["receipt_id"]
    assert _decide(capsys, receipt) == (0, "")
    code, shown, _ = _run(capsys, "show", "--id", DECISION_ID)
    assert code == 0
    assert shown["decision"]["status"] == "DECIDED"  # type: ignore[index]
    assert shown["decision"]["chosen_option_id"] == OPTION_A  # type: ignore[index]
    assert shown["decision"]["presence_receipt_id"] == receipt  # type: ignore[index]
    assert shown["last_event"]["actor_kind"] == "human"  # type: ignore[index]
    assert shown["last_event"]["source"] == "cli"  # type: ignore[index]
    assert [o["label"] for o in shown["options"]] == ["A", "B"]  # type: ignore[index]
    assert [a["name"] for a in shown["assumptions"]] == ["plant_pole"]  # type: ignore[index]
    assert shown["evidence"] == [] and shown["successors"] == []  # type: ignore[index]


def test_replayed_receipt_is_refused(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    receipt = _ready(conn)
    assert _decide(capsys, receipt)[0] == 0
    code, err = _decide(capsys, receipt)
    assert code == 1 and "not allowed" in err
    used = conn.execute(
        "SELECT used_at FROM presence_receipts WHERE receipt_id = ?", (receipt,)
    ).fetchone()
    assert used[0] is not None


def test_proposed_to_decided_is_refused(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    receipt = presence.issue_receipt(conn, DECISION_ID, OPTION_A, actor_id="owner")["receipt_id"]
    code, err = _decide(capsys, receipt)
    assert code == 1 and "PROPOSED -> DECIDED" in err
    assert decisions.get_decision(conn, DECISION_ID)["status"] == "PROPOSED"


def test_non_operator_and_empty_rationale_are_refused_and_keep_the_receipt(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    receipt = _ready(conn)
    code, err = _decide(capsys, receipt, "--actor", "openmind")
    assert code == 1 and "only the human operator" in err
    code, err = _decide(capsys, receipt, "--rationale", "   ")
    assert code == 1 and "rationale" in err
    assert decisions.get_decision(conn, DECISION_ID)["status"] == "READY"
    assert _decide(capsys, receipt)[0] == 0  # the refusals did not burn the receipt


def test_bogus_receipt_is_refused(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    _ready(conn)
    code, err = _decide(capsys, "PR-forged")
    assert code == 1 and "receipt not found" in err


def test_assume_on_open_decision_upserts_and_logs(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["assume", "--id", DECISION_ID, "--name", "wn", "--value", "7.07"]
    code, out, _ = _run(
        capsys, *argv, "--unit", "rad/s", "--source", "spec", "--confidence", "CITED"
    )
    assert code == 0 and out == {"changed": True, "decision_id": DECISION_ID, "successor": None}
    code, out, _ = _run(
        capsys, *argv, "--unit", "rad/s", "--source", "spec", "--confidence", "CITED"
    )
    assert out == {"changed": False, "decision_id": DECISION_ID, "successor": None}
    shown = decisions.show(conn, DECISION_ID)
    wn = [a for a in shown["assumptions"] if a["name"] == "wn"]  # type: ignore[union-attr]
    assert wn[0]["unit"] == "rad/s" and wn[0]["validated"] == 0
    event = shown["last_event"]
    assert event["reason"] == "assumption set: wn"  # type: ignore[index]
    assert json.loads(event["payload_json"])["value"] == "7.07"  # type: ignore[index]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--value", "7", "--unit", "rad/s;DROP", "--confidence", "CITED"], "invalid unit"),
        (["--value", "fast", "--unit", "rad/s", "--confidence", "CITED"], "finite number"),
        (["--value", "nan", "--unit", "rad/s", "--confidence", "CITED"], "finite number"),
        (["--value", "7", "--confidence", "COMPUTED"], "COMPUTED needs a run_id"),
        (["--value", "7", "--confidence", "COMPUTED", "--run-id", "R-x"], "unknown run_id"),
        (["--value", "7", "--source", " ", "--confidence", "CITED"], "name and a source"),
    ],
)
def test_assume_boundary_validation(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str], extra: list[str], message: str
) -> None:
    argv = ["assume", "--id", DECISION_ID, "--name", "wn", "--source", "spec", *extra]
    code, _out, err = _run(capsys, *argv)
    assert code == 1 and message in err
    assert conn.execute("SELECT count(*) FROM assumptions WHERE name = 'wn'").fetchone()[0] == 0


def test_assume_computed_records_evidence_with_run_id(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO runs (run_id, ts_start, project, mode, harness, model, status, host)"
        " VALUES ('R-1', '2026-12-12T00:00:00+00:00', 'fx', 'sim', 'py', 'none', 'ok', 'pc')"
    )
    assumption = decisions.Assumption("Kp", "7", "", "coefficient matching", "COMPUTED", "R-1")
    decisions.set_assumption(conn, DECISION_ID, assumption, actor=HUMAN)
    (evidence,) = decisions.show(conn, DECISION_ID)["evidence"]  # type: ignore[misc]
    assert evidence["kind"] == "COMPUTED" and evidence["run_id"] == "R-1"
    assert evidence["assumption_id"] == f"{DECISION_ID}:Kp"


def test_assume_on_decided_opens_successor_and_never_mutates(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    _decided(conn)
    before = decisions.show(conn, DECISION_ID)
    argv = ["assume", "--id", DECISION_ID, "--name", "plant_pole", "--value", "4", "--unit", "1/s"]
    _code, out, _ = _run(capsys, *argv, "--source", "bench test", "--confidence", "ESTIMATED")
    assert out == {"changed": True, "decision_id": DECISION_ID, "successor": f"{DECISION_ID}-R1"}
    after = decisions.show(conn, DECISION_ID)
    assert after["decision"] == before["decision"]
    assert after["assumptions"] == before["assumptions"]
    assert after["successors"] == [{"decision_id": f"{DECISION_ID}-R1", "status": "PROPOSED"}]
    flag = after["last_event"]
    assert flag["from_status"] == flag["to_status"] == "DECIDED"  # type: ignore[index]
    assert json.loads(flag["payload_json"]) == {"successor": f"{DECISION_ID}-R1"}  # type: ignore[index]
    successor = decisions.show(conn, f"{DECISION_ID}-R1")
    assert successor["decision"]["status"] == "PROPOSED"  # type: ignore[index]
    assert json.loads(successor["decision"]["context_json"])["supersedes"] == DECISION_ID  # type: ignore[index]
    assert [a["value"] for a in successor["assumptions"]] == ["4"]  # type: ignore[union-attr]
    assert [o["label"] for o in successor["options"]] == ["A", "B"]  # type: ignore[union-attr]
    again = decisions.Assumption("zeta", "0.707", "", "spec", "CITED")
    result = decisions.set_assumption(conn, DECISION_ID, again, actor=HUMAN)
    assert result["successor"] == f"{DECISION_ID}-R1"  # reused, not a second successor


def test_assumption_change_invalidates_an_outstanding_receipt(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    receipt = _ready(conn)
    changed = decisions.Assumption("plant_pole", "3.5", "1/s", "bench", "ESTIMATED")
    decisions.set_assumption(conn, DECISION_ID, changed, actor=HUMAN)
    code, err = _decide(capsys, receipt)
    assert code == 1 and "invalid, expired or already used" in err


def test_reevaluate_flags_open_and_opens_successor_for_decided(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _run(capsys, "reevaluate", "--id", DECISION_ID, "--reason", "source retracted")
    assert out == {"decision_id": DECISION_ID, "successor": None}
    assert "flagged for reevaluation" in decisions.show(conn, DECISION_ID)["last_event"]["reason"]  # type: ignore[index]
    _decided(conn)
    code, out, _ = _run(capsys, "reevaluate", "--id", DECISION_ID, "--reason", "receipt revoked")
    assert code == 0 and out == {"decision_id": DECISION_ID, "successor": f"{DECISION_ID}-R1"}
    assert decisions.get_decision(conn, DECISION_ID)["status"] == "DECIDED"


def test_reevaluate_refuses_empty_reason_and_superseded(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _out, err = _run(capsys, "reevaluate", "--id", DECISION_ID, "--reason", " ")
    assert code == 1 and "needs a reason" in err
    decisions.transition(conn, DECISION_ID, "SUPERSEDED", actor=HUMAN)
    code, _out, err = _run(capsys, "reevaluate", "--id", DECISION_ID, "--reason", "x")
    assert code == 1 and "SUPERSEDED" in err


def test_show_unknown_decision_and_unmigrated_db(
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code, _out, err = _run(capsys, "show", "--id", "nope")
    assert code == 1 and "decision not found" in err
    monkeypatch.setenv("C5T_DB", str(tmp_path / "empty.db"))
    code, _out, err = _run(capsys, "show", "--id", DECISION_ID)
    assert code == 2 and err.startswith("c5t decision:")


def test_params_are_strict() -> None:
    method = decisions_cli.METHODS["decision.get"]
    for bad, message in (
        ([], "object"),
        ({}, "missing"),
        ({"decision_id": "x", "extra": "y"}, "unknown"),
        ({"decision_id": 1}, "string"),
    ):
        with pytest.raises(decisions_cli.ParamsError, match=message):
            decisions_cli.check_params(method, bad)


def test_commands_are_reachable_via_the_w0_registry() -> None:
    args = cli.build_parser().parse_args(["decision", "show", "--id", "x"])
    assert args.func is decisions_cli.run and args.method == "decision.get"
    assert set(decisions_cli.METHODS) == {
        "decision.get",
        "decision.ready",
        "assumption.set",
        "decision.reevaluate",
        "decision.decide",
    }


@pytest.mark.parametrize("marker", sorted(merge.AGENT_ENV_MARKERS))
def test_an_agent_using_the_operator_id_is_recorded_as_agent_and_cannot_decide(
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    marker: str,
) -> None:
    monkeypatch.setenv(marker, "1")
    code, out, _ = _run(capsys, "ready", "--id", DECISION_ID, "--reason", "gains derived")
    assert code == 0 and out["status"] == "READY"  # type: ignore[index]
    code, shown, _ = _run(capsys, "show", "--id", DECISION_ID)
    assert shown["last_event"]["actor_kind"] == "agent"  # type: ignore[index]
    receipt = presence.issue_receipt(conn, DECISION_ID, OPTION_A, actor_id="owner")["receipt_id"]
    code, err = _decide(capsys, receipt)
    assert code != 0 and "only the human operator can decide" in err
