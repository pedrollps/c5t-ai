"""Test intent s3, including external ref set appends event without touching intent."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

from c5t.verification.loop import cli, db, intent


@pytest.fixture
def conn(migrated_db: Path) -> Generator[sqlite3.Connection, None, None]:
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


@contextmanager
def _env(name: str, value: str) -> Generator[None, None, None]:
    original = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if original is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = original


def _db_path(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA database_list").fetchone()
    assert row is not None
    return str(row[2])


def _intent_id(number: int) -> str:
    return f"CI-{number:012x}"


def _insert_intent(
    conn: sqlite3.Connection,
    number: int,
    *,
    created_at: str | None = None,
    branch: str = "f/s3",
    status: str = "open",
    title: str | None = None,
    kind: str = "chore",
) -> str:
    intent_id = _intent_id(number)
    conn.execute(
        "INSERT INTO change_intents"
        " (intent_id, created_at, kind, title, scope_json, tests_json, risk, status,"
        "  detail, branch)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            intent_id,
            created_at or f"2026-12-02T10:00:{number:02d}+00:00",
            kind,
            title or f"Intent {number}",
            json.dumps(["calc.py"]),
            "[]",
            "low",
            status,
            "",
            branch,
        ),
    )
    return intent_id


def _run(capsys: pytest.CaptureFixture[str], args: list[str]) -> tuple[int, dict[str, object]]:
    code = cli.main(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out) if captured.out.strip() else {}
    assert isinstance(payload, dict)
    return code, payload


def _set_ref(
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    intent_id: str,
    value: str,
    *,
    source: str | None = None,
) -> tuple[int, dict[str, object]]:
    args = ["intent", "external-ref", "set", "--id", intent_id, "--ref", value, "--json"]
    if source is not None:
        args[5:5] = ["--source", source]
    with _env("C5T_DB", _db_path(conn)):
        return _run(capsys, args)


def _events(conn: sqlite3.Connection, intent_id: str) -> list[dict[str, object]]:
    rows = conn.execute(
        "SELECT event_id, ts, action, detail FROM change_intent_events"
        " WHERE intent_id = ? ORDER BY event_id",
        (intent_id,),
    ).fetchall()
    return [
        {
            "event_id": int(row["event_id"]),
            "ts": str(row["ts"]),
            "action": str(row["action"]),
            "detail": json.loads(str(row["detail"])) if str(row["detail"]) else None,
        }
        for row in rows
    ]


def test_external_ref_set_appends_event_without_touching_intent(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    intent_id = _insert_intent(conn, 1)
    before = conn.execute(
        "SELECT status, detail, base_sha, scope_sha FROM change_intents WHERE intent_id = ?",
        (intent_id,),
    ).fetchone()
    assert before is not None

    code, payload = _set_ref(conn, capsys, intent_id, "  all-123  ")

    assert code == 0
    assert payload["intent_id"] == intent_id
    assert payload["provider"] == "linear"
    assert payload["external_id"] == "ALL-123"
    assert payload["url"] is None
    assert payload["source"] == "human"
    assert payload["valid"] is True
    assert isinstance(payload["event_id"], int)
    assert payload["event_id"] > 0

    events = _events(conn, intent_id)
    assert len(events) == 1
    assert events[0]["action"] == "external_ref_set"
    assert events[0]["event_id"] == payload["event_id"]
    detail = events[0]["detail"]
    assert detail == {
        "entity_id": intent_id,
        "external_id": "ALL-123",
        "provider": "linear",
        "source": "human",
        "validated_at": payload["ts"],
    }
    after = conn.execute(
        "SELECT status, detail, base_sha, scope_sha FROM change_intents WHERE intent_id = ?",
        (intent_id,),
    ).fetchone()
    assert after == before


def test_external_ref_set_url_derives_key_and_preserves_url(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    intent_id = _insert_intent(conn, 2)
    url = "https://linear.app/c5t/issue/ALL-9/titulo?source=conduit"

    code, payload = _set_ref(conn, capsys, intent_id, url)

    assert code == 0
    assert payload["external_id"] == "ALL-9"
    assert payload["url"] == url
    events = _events(conn, intent_id)
    assert events[0]["detail"]["url"] == url  # type: ignore[index]
    assert events[0]["detail"]["external_id"] == "ALL-9"  # type: ignore[index]


def test_external_ref_set_allows_subdomain_host(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    intent_id = _insert_intent(conn, 3)
    url = "https://c5t.linear.app/c5t/issue/ALL-77/slug"

    code, payload = _set_ref(conn, capsys, intent_id, url)

    assert code == 0
    assert payload["external_id"] == "ALL-77"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "javascript:alert(1)",
        "file:///C:/Windows/win.ini",
        "data:text/html,<script>alert(1)</script>",
        "http://linear.app/c5t/issue/ALL-1",
        "https://linear.app.evil.com/c5t/issue/ALL-1",
        "https://evil-linear.app/c5t/issue/ALL-1",
        "https://linearapp.com/c5t/issue/ALL-1",
        "https://user:pass@linear.app/c5t/issue/ALL-1",
        "https://linear.app:443/c5t/issue/ALL-1",
        "https://linear.app:bad/c5t/issue/ALL-1",
        "https://linear.app/c5t/issue/ALL-1#fragment",
        "https://linear.app/c5t/issue/ALL-1%00",
        "https://linear.app/c5t/issue/ALL-1%0a",
        "https://linear.app/c5t/project/ALL-1",
        "https://linear.app/issue/ALL-1",
        "linear.app/c5t/issue/ALL-1",
        "ALL-",
        "A-1",
        "ALL-12a",
        "ALL--12",
        "ALL 1",
        "ALL-1\nALL-2",
        "ALL-1\tALL-2",
        "https://l\u0456near.app/c5t/issue/ALL-1",
        "https://linear.app/c5t/issue/ALL-1\\evil",
        "A" * 1499 + "-1",
    ],
)
def test_external_ref_set_rejects_invalid_values(
    conn: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    value: str,
) -> None:
    intent_id = _insert_intent(conn, 4)

    code, payload = _set_ref(conn, capsys, intent_id, value)

    assert code == 2
    assert payload["ok"] is False
    error = payload["error"]
    assert isinstance(error, dict)
    assert error["code"] == "invalid_external_ref"
    assert _events(conn, intent_id) == []


def test_external_ref_set_rejects_missing_intent_and_bad_source(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    missing, payload = _set_ref(conn, capsys, _intent_id(99), "ALL-1")
    assert missing == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "intent_not_found"  # type: ignore[index]

    intent_id = _insert_intent(conn, 5)
    bad_source, payload = _set_ref(conn, capsys, intent_id, "ALL-1", source="agent")
    assert bad_source == 2
    assert payload["error"]["code"] == "usage"  # type: ignore[index]
    assert _events(conn, intent_id) == []


def test_external_ref_set_allows_verified_and_rejects_canceled_status(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    verified = _insert_intent(conn, 6, status="verified")
    canceled = _insert_intent(conn, 7, status="canceled")

    code, payload = _set_ref(conn, capsys, verified, "ALL-1")
    assert code == 0
    assert payload["valid"] is True
    code, payload = _set_ref(conn, capsys, canceled, "ALL-2")
    assert code == 2
    assert payload["error"]["code"] == "intent_not_open"  # type: ignore[index]
    assert _events(conn, canceled) == []


def test_s3_json_error_envelope_covers_show(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(
            capsys,
            ["intent", "show", "--id", "CI-000000000000", "--json"],
        )
    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "intent_not_found"  # type: ignore[index]


def test_external_ref_duplicates_across_intents_and_latest_wins(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    first = _insert_intent(conn, 8, created_at="2026-12-02T10:00:00+00:00")
    second = _insert_intent(conn, 9, created_at="2026-12-02T09:00:00+00:00")

    assert _set_ref(conn, capsys, first, "ALL-1")[0] == 0
    assert _set_ref(conn, capsys, second, "ALL-1")[0] == 0
    assert _set_ref(conn, capsys, first, "ALL-2")[0] == 0

    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "list", "--json"])
    assert code == 0
    items = {item["intent_id"]: item for item in payload["intents"]}  # type: ignore[union-attr]
    assert items[first]["external_ref"]["external_id"] == "ALL-2"  # type: ignore[index]
    assert items[second]["external_ref"]["external_id"] == "ALL-1"  # type: ignore[index]
    assert len(_events(conn, first)) == 2
    assert len(_events(conn, second)) == 1


def test_list_filters_status_and_hides_terminal_by_default(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    _insert_intent(conn, 10, status="open", branch="f/s3")
    _insert_intent(conn, 11, status="verified", branch="f/s3")
    _insert_intent(conn, 12, status="failed", branch="other")
    _insert_intent(conn, 13, status="superseded", branch="f/s3")
    _insert_intent(conn, 14, status="canceled", branch="f/s3")

    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "list", "--json"])
        assert code == 0
        assert payload["total"] == 3
        statuses = {item["status"] for item in payload["intents"]}  # type: ignore[union-attr]
        assert statuses == {"open", "verified", "failed"}

        code, payload = _run(capsys, ["intent", "list", "--status", "canceled", "--json"])
        assert code == 0
        assert payload["total"] == 1
        assert [item["status"] for item in payload["intents"]] == ["canceled"]  # type: ignore[union-attr]

        code, payload = _run(capsys, ["intent", "list", "--branch", "f/s3", "--json"])
        assert code == 0
        assert payload["total"] == 2
        assert {item["branch"] for item in payload["intents"]} == {"f/s3"}  # type: ignore[union-attr]


def test_list_paginates_with_real_total_and_stable_order(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = [
        _insert_intent(conn, 20, created_at="2026-12-02T10:00:00+00:00"),
        _insert_intent(conn, 21, created_at="2026-12-02T10:01:00+00:00"),
        _insert_intent(conn, 22, created_at="2026-12-02T10:02:00+00:00"),
        _insert_intent(conn, 23, created_at="2026-12-02T10:03:00+00:00"),
        _insert_intent(conn, 24, created_at="2026-12-02T10:04:00+00:00"),
    ]
    with _env("C5T_DB", _db_path(conn)):
        code, page_one = _run(capsys, ["intent", "list", "--limit", "2", "--json"])
        assert code == 0
        assert page_one["total"] == 5
        code, page_two = _run(capsys, ["intent", "list", "--limit", "2", "--offset", "2", "--json"])
        assert code == 0
        assert page_two["total"] == 5
    first_page = [item["intent_id"] for item in page_one["intents"]]  # type: ignore[union-attr]
    second_page = [item["intent_id"] for item in page_two["intents"]]  # type: ignore[union-attr]
    assert first_page == [ids[4], ids[3]]
    assert second_page == [ids[2], ids[1]]
    assert len(set(first_page + second_page)) == 4
    assert ids[0] not in first_page + second_page


def test_list_projects_external_ref_and_last_verify(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    plain = _insert_intent(conn, 30, created_at="2026-12-02T10:00:00+00:00")
    tracked = _insert_intent(conn, 31, created_at="2026-12-02T10:01:00+00:00")
    intent._log(
        conn, tracked, "verified", json.dumps({"scope_sha": "a"}), "2026-12-02T10:02:00+00:00"
    )
    intent._log(conn, tracked, "failed", json.dumps({"reason": "red"}), "2026-12-02T10:03:00+00:00")
    intent._log(
        conn,
        tracked,
        "verify_error",
        json.dumps({"reason": "timeout"}),
        "2026-12-02T10:04:00+00:00",
    )
    assert _set_ref(conn, capsys, tracked, "ALL-31")[0] == 0

    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "list", "--json"])
    assert code == 0
    items = {item["intent_id"]: item for item in payload["intents"]}  # type: ignore[union-attr]
    assert items[plain]["external_ref"] is None  # type: ignore[index]
    assert items[plain]["last_verify"] is None  # type: ignore[index]
    ref = items[tracked]["external_ref"]  # type: ignore[index]
    assert ref["provider"] == "linear"
    assert ref["external_id"] == "ALL-31"
    assert ref["url"] is None
    assert ref["source"] == "human"
    assert ref["valid"] is True
    verify = items[tracked]["last_verify"]  # type: ignore[index]
    assert verify["action"] == "verify_error"
    assert verify["ts"] == "2026-12-02T10:04:00+00:00"
    assert set(verify) == {"event_id", "ts", "action"}


def test_list_marks_invalid_and_unstructured_stored_refs(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    unsafe = _insert_intent(conn, 40, created_at="2026-12-02T10:00:00+00:00")
    broken = _insert_intent(conn, 41, created_at="2026-12-02T09:00:00+00:00")
    mismatched = _insert_intent(conn, 42, created_at="2026-12-02T08:00:00+00:00")
    intent._log(
        conn,
        unsafe,
        "external_ref_set",
        json.dumps(
            {
                "entity_id": unsafe,
                "provider": "linear",
                "external_id": "ALL-1",
                "url": "javascript:alert(1)",
                "source": "human",
                "validated_at": "2026-12-02T10:00:00+00:00",
            }
        ),
        "2026-12-02T10:00:00+00:00",
    )
    intent._log(conn, broken, "external_ref_set", "not json", "2026-12-02T09:00:00+00:00")
    intent._log(
        conn,
        mismatched,
        "external_ref_set",
        json.dumps(
            {
                "entity_id": _intent_id(77),
                "provider": "linear",
                "external_id": "ALL-1",
                "source": "human",
                "validated_at": "2026-12-02T08:00:00+00:00",
            }
        ),
        "2026-12-02T08:00:00+00:00",
    )

    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "list", "--json"])
    assert code == 0
    items = {item["intent_id"]: item for item in payload["intents"]}  # type: ignore[union-attr]
    unsafe_ref = items[unsafe]["external_ref"]  # type: ignore[index]
    assert unsafe_ref["valid"] is False
    assert unsafe_ref["reason"] == "url_invalid"
    assert unsafe_ref["url"] == "javascript:alert(1)"
    broken_ref = items[broken]["external_ref"]  # type: ignore[index]
    assert broken_ref["valid"] is False
    assert broken_ref["reason"] == "unstructured"
    mismatched_ref = items[mismatched]["external_ref"]  # type: ignore[index]
    assert mismatched_ref["valid"] is False
    assert mismatched_ref["reason"] == "entity_mismatch"


def test_intent_events_are_ordered_ascending_and_limited(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    intent_id = _insert_intent(conn, 50)
    intent._log(conn, intent_id, "created", "chore", "2026-12-02T09:00:00+00:00")
    intent._log(conn, intent_id, "note", json.dumps({"text": "one"}), "2026-12-02T09:01:00+00:00")
    intent._log(conn, intent_id, "note", json.dumps({"text": "two"}), "2026-12-02T09:02:00+00:00")

    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "events", "--id", intent_id, "--json"])
        assert code == 0
        assert payload["intent_id"] == intent_id
        events = payload["events"]
        assert isinstance(events, list)
        assert [event["action"] for event in events] == ["created", "note", "note"]
        assert [event["event_id"] for event in events] == sorted(
            event["event_id"] for event in events
        )
        assert set(events[0]) == {"event_id", "ts", "action", "detail"}

        code, payload = _run(
            capsys, ["intent", "events", "--id", intent_id, "--limit", "2", "--json"]
        )
        assert code == 0
        events = payload["events"]
        assert [event["detail"] for event in events] == [
            json.dumps({"text": "one"}),
            json.dumps({"text": "two"}),
        ]


def test_core_apis_validate_arguments_without_the_cli(
    conn: sqlite3.Connection,
) -> None:
    empty = intent.list_intents(conn)
    assert empty.to_dict() == {"intents": [], "total": 0}
    with pytest.raises(intent.IntentValidationError):
        intent.list_intents(conn, status="bogus")
    intent_id = _insert_intent(conn, 43)
    with pytest.raises(intent.IntentValidationError):
        intent.intent_events(conn, intent_id, limit=0)
    with pytest.raises(intent.IntentValidationError):
        intent.external_ref_set(conn, intent_id, value="ALL-1", source="agent")


def test_list_marks_provider_key_and_url_mismatches(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    wrong_provider = _insert_intent(conn, 44, created_at="2026-12-02T10:03:00+00:00")
    wrong_key = _insert_intent(conn, 45, created_at="2026-12-02T10:02:00+00:00")
    mismatch = _insert_intent(conn, 46, created_at="2026-12-02T10:01:00+00:00")
    not_object = _insert_intent(conn, 47, created_at="2026-12-02T10:00:00+00:00")
    payloads = {
        wrong_provider: {
            "entity_id": wrong_provider,
            "provider": "jira",
            "external_id": "ALL-1",
            "source": "human",
            "validated_at": "2026-12-02T10:03:00+00:00",
        },
        wrong_key: {
            "entity_id": wrong_key,
            "provider": "linear",
            "external_id": "bad",
            "source": "human",
            "validated_at": "2026-12-02T10:02:00+00:00",
        },
        mismatch: {
            "entity_id": mismatch,
            "provider": "linear",
            "external_id": "ALL-2",
            "url": "https://linear.app/c5t/issue/ALL-1/slug",
            "source": "human",
            "validated_at": "2026-12-02T10:01:00+00:00",
        },
    }
    for intent_id, payload in payloads.items():
        intent._log(
            conn,
            intent_id,
            "external_ref_set",
            json.dumps(payload),
            str(payload["validated_at"]),
        )
    intent._log(conn, not_object, "external_ref_set", "[]", "2026-12-02T10:00:00+00:00")

    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "list", "--json"])
    assert code == 0
    items = {item["intent_id"]: item for item in payload["intents"]}  # type: ignore[union-attr]
    assert items[wrong_provider]["external_ref"]["reason"] == "provider_invalid"  # type: ignore[index]
    assert items[wrong_key]["external_ref"]["reason"] == "external_id_invalid"  # type: ignore[index]
    assert items[mismatch]["external_ref"]["reason"] == "external_id_mismatch"  # type: ignore[index]
    assert items[not_object]["external_ref"]["reason"] == "unstructured"  # type: ignore[index]


def test_list_rejects_out_of_range_pagination(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "list", "--limit", "501", "--json"])
        assert code == 2
        assert payload["error"]["code"] == "usage"  # type: ignore[index]
        code, payload = _run(capsys, ["intent", "list", "--offset", "-1", "--json"])
        assert code == 2
        assert payload["error"]["code"] == "usage"  # type: ignore[index]


def test_list_emits_pending_migrations_envelope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "stale.db"
    connection = db.connect(target)
    connection.close()

    with _env("C5T_DB", str(target)):
        code, payload = _run(capsys, ["intent", "list", "--json"])

    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == "pending_migrations"  # type: ignore[index]


def test_intent_events_and_list_emit_json_error_envelopes(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    with _env("C5T_DB", _db_path(conn)):
        code, payload = _run(capsys, ["intent", "events", "--id", _intent_id(98), "--json"])
        assert code == 2
        assert payload == {
            "ok": False,
            "error": {
                "code": "intent_not_found",
                "message": f"intent not found: {_intent_id(98)}",
            },
        }

        code, payload = _run(capsys, ["intent", "list", "--limit", "0", "--json"])
        assert code == 2
        assert payload["ok"] is False
        assert payload["error"]["code"] == "usage"  # type: ignore[index]

        code, payload = _run(capsys, ["intent", "list", "--limit", "abc", "--json"])
        assert code == 2
        assert payload["ok"] is False
        assert payload["error"]["code"] == "usage"  # type: ignore[index]
