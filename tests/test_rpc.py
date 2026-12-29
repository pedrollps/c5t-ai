"""B10/F1.1: ``c5t rpc`` JSON-RPC 2.0 over stdio, fuzzed per ADR-0017 item 5."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from _fx2nd import DECISION_ID, OPTION_A, seed

from c5t.core import db
from c5t.decisions.records import decisions, presence, rpc
from c5t.verification.loop import merge

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def conn(migrated_db: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    monkeypatch.setenv("C5T_OPERATOR_ID", "owner")
    for marker in merge.AGENT_ENV_MARKERS:  # these tests play the human operator
        monkeypatch.delenv(marker, raising=False)
    connection = db.connect(migrated_db)
    seed(connection)
    yield connection
    connection.close()


def _frame(method: str, params: object, request_id: object = 1) -> bytes:
    body = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
    return json.dumps(body).encode() + b"\n"


def _serve(conn: sqlite3.Connection, data: bytes) -> list[dict[str, object]]:
    out = io.BytesIO()
    assert rpc.serve(conn, io.BytesIO(data), out) == 0
    return [json.loads(line) for line in out.getvalue().splitlines()]


def _error_code(response: dict[str, object]) -> int:
    return response["error"]["code"]  # type: ignore[index,no-any-return]


def _receipt(conn: sqlite3.Connection) -> str:
    return presence.issue_receipt(conn, DECISION_ID, OPTION_A, actor_id="owner")["receipt_id"]


def test_happy_path_for_every_method(conn: sqlite3.Connection) -> None:
    ready, assume = (
        _frame("decision.ready", {"decision_id": DECISION_ID}, 1),
        _frame(
            "assumption.set",
            {
                "decision_id": DECISION_ID,
                "name": "zeta",
                "value": "0.707",
                "source": "spec",
                "confidence": "CITED",
            },
            "two",
        ),
    )
    reevaluate = _frame("decision.reevaluate", {"decision_id": DECISION_ID, "reason": "check"}, 3)
    first = _serve(conn, ready + assume + reevaluate)
    assert [r["id"] for r in first] == [1, "two", 3]
    assert first[0]["result"]["status"] == "READY"  # type: ignore[index]
    assert first[1]["result"]["changed"] is True  # type: ignore[index]
    assert first[2]["result"]["successor"] is None  # type: ignore[index]
    decide = _frame(
        "decision.decide",
        {"decision_id": DECISION_ID, "receipt_id": _receipt(conn), "rationale": "Kp=7, Ki=50"},
        4,
    )
    second = _serve(conn, decide + _frame("decision.get", {"decision_id": DECISION_ID}, 5))
    assert second[0]["result"]["status"] == "DECIDED"  # type: ignore[index]
    shown = second[1]["result"]
    assert shown["decision"]["chosen_option_id"] == OPTION_A  # type: ignore[index]
    assert shown["last_event"]["source"] == "rpc"  # type: ignore[index]


def test_decide_without_valid_receipt_is_refused(conn: sqlite3.Connection) -> None:
    decisions.transition(conn, DECISION_ID, "READY", actor=decisions.Actor("human", "owner"))
    params = {"decision_id": DECISION_ID, "rationale": "x"}
    forged, missing, agent = _serve(
        conn,
        _frame("decision.decide", {**params, "receipt_id": "PR-forged"}, 1)
        + _frame("decision.decide", params, 2)
        + _frame("decision.decide", {**params, "receipt_id": _receipt(conn), "actor": "bot"}, 3),
    )
    assert _error_code(forged) == rpc.DECISION_REFUSED
    assert "receipt not found" in forged["error"]["message"]  # type: ignore[index]
    assert _error_code(missing) == rpc.INVALID_PARAMS
    assert _error_code(agent) == rpc.DECISION_REFUSED
    assert decisions.get_decision(conn, DECISION_ID)["status"] == "READY"


def test_oversized_frame_is_refused_and_the_loop_continues(conn: sqlite3.Connection) -> None:
    big = b'{"x":"' + b"a" * (rpc.MAX_FRAME + 10) + b'"}\n'
    oversized, ok = _serve(conn, big + _frame("decision.get", {"decision_id": DECISION_ID}, 7))
    assert _error_code(oversized) == rpc.INVALID_REQUEST and oversized["id"] is None
    assert ok["id"] == 7 and "result" in ok


@pytest.mark.parametrize(
    ("frame", "code"),
    [
        (b'\xff\xfe{"jsonrpc":"2.0","id":1,"method":"decision.get"}\n', rpc.PARSE_ERROR),
        (b'{"jsonrpc":"2.0","id":1,\n', rpc.PARSE_ERROR),
        (b"[" * 50_000 + b"\n", rpc.PARSE_ERROR),
        (b'{"jsonrpc":"2.0","id":' + b"9" * 5000 + b',"method":"decision.get"}\n', rpc.PARSE_ERROR),
        (_frame("decision.get", {"decision_id": "x"}, 2**60), rpc.INVALID_REQUEST),
        (_frame("decision.get", {"decision_id": "x"}, "i" * 1000), rpc.INVALID_REQUEST),
        (_frame("decision.get", {"decision_id": "x"}, 1.5), rpc.INVALID_REQUEST),
        (_frame("decision.get", {"decision_id": "x"}, None), rpc.INVALID_REQUEST),
        (b'[{"jsonrpc":"2.0","id":1,"method":"decision.get"}]\n', rpc.INVALID_REQUEST),
        (b'{"jsonrpc":"1.0","id":1,"method":"decision.get"}\n', rpc.INVALID_REQUEST),
    ],
)
def test_malformed_frames_become_errors_with_null_id(
    conn: sqlite3.Connection, frame: bytes, code: int
) -> None:
    (response,) = _serve(conn, frame)
    assert _error_code(response) == code
    assert response["id"] in (None, 1)


@pytest.mark.parametrize("method", ["system.exec", "decision.delete", "__import__", ""])
def test_unknown_method_is_refused(conn: sqlite3.Connection, method: str) -> None:
    (response,) = _serve(conn, _frame(method, {}, "q"))
    assert _error_code(response) == rpc.METHOD_NOT_FOUND and response["id"] == "q"


@pytest.mark.parametrize(
    "params", [[], {"decision_id": 1}, {"decision_id": DECISION_ID, "sql": "DROP"}]
)
def test_invalid_params_are_refused(conn: sqlite3.Connection, params: object) -> None:
    (response,) = _serve(conn, _frame("decision.get", params))
    assert _error_code(response) == rpc.INVALID_PARAMS


def test_timeout_interrupts_and_rolls_back_decide(conn: sqlite3.Connection) -> None:
    decisions.transition(conn, DECISION_ID, "READY", actor=decisions.Actor("human", "owner"))
    receipt = _receipt(conn)
    frame = _frame(
        "decision.decide", {"decision_id": DECISION_ID, "receipt_id": receipt, "rationale": "x"}
    )
    response = rpc.handle(conn, frame, timeout_s=0.0, steps=1)
    assert _error_code(response) == rpc.TIMEOUT
    assert not conn.in_transaction
    used = conn.execute("SELECT used_at FROM presence_receipts WHERE receipt_id = ?", (receipt,))
    assert used.fetchone()[0] is None
    assert decisions.get_decision(conn, DECISION_ID)["status"] == "READY"
    again = rpc.handle(conn, frame)  # the handler was removed: the next request runs
    assert again["result"]["status"] == "DECIDED"  # type: ignore[index]


def test_internal_errors_do_not_leak(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE evidence")
    response = rpc.handle(conn, _frame("decision.get", {"decision_id": DECISION_ID}))
    assert response["error"] == {"code": rpc.INTERNAL_ERROR, "message": "internal error"}


def test_blank_lines_are_skipped(conn: sqlite3.Connection) -> None:
    assert _serve(conn, b"\n  \n") == []


def test_cli_process_answers_and_exits_on_eof(migrated_db: Path) -> None:
    env = {**os.environ, "C5T_DB": str(migrated_db), "C5T_OPERATOR_ID": "owner"}
    data = _frame("decision.get", {"decision_id": "missing"}) + b"\xff\n"
    proc = subprocess.run(
        [sys.executable, "-m", "c5t.verification.loop.cli", "rpc"],
        cwd=REPO,
        env=env,
        input=data,
        capture_output=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    refused, parse = (json.loads(line) for line in proc.stdout.splitlines())
    assert _error_code(refused) == rpc.DECISION_REFUSED
    assert _error_code(parse) == rpc.PARSE_ERROR
