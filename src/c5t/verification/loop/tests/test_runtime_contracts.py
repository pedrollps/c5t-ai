"""Exercise SQLite row hydration, merge denial and Windows verifier metadata."""

import sqlite3
from contextlib import closing
from dataclasses import asdict

from c5t.core import db
from c5t.verification.loop import antigaming, canary, gate, intent, models, verifier


def test_persisted_models(tmp_path):
    with closing(db.connect(tmp_path / "test.db")) as conn:
        assert conn.row_factory is sqlite3.Row
        assert db.migrate(conn) > 0
        assert db.migrate(conn) == 0
        row = conn.execute("""
            SELECT 'p' plan_id, 'c5t' project, 'draft' status, 'spec' spec_path,
            't1' created_at, 'r' run_id, 't1' ts_start, 't2' ts_end,
            'code' mode, 'local' harness, 'm' model, 'pc' host, 'abc' commit_sha,
            0.25 cost_usd, 14 tokens_out, 'private' data_class, 3 event_id,
            't' ts, 'check' kind, 'worker' actor, '{"ok":true}' payload_json,
            'g' grant_id, 'T2' tier, 'hash' action_hash, 'n' nonce, 60 ttl_s,
            'pc' channel, 2 call_id, 'local' provider, 'free' billing_mode, 1 quota_hit,
            4 gate_id, 'cc' gate, 'quality' track, 1 passed, '{}' details_json,
            'fb' fb_id, 'timeout' reason, 'human' reviewed_by, 't3' expires_at
        """).fetchone()
        plan = models.Plan.from_row(row)
        run = models.Run.from_row(row)
        event = models.Event.from_row(row)
        grant = models.Grant.from_row(row)
        call = models.LLMCall.from_row(row)
        result = models.GateResult.from_row(row)
        fallback = models.Fallback.from_row(row)
    assert plan.spec_path == "spec" and plan.created_at == run.ts_start == "t1"
    assert run.ts_end == "t2" and run.commit_sha == "abc"
    assert run.data_class == event.data_class == call.data_class == "private"
    assert event.payload_json == '{"ok":true}'
    assert (grant.grant_id, grant.tier, grant.action_hash, grant.channel) == (
        "g",
        "T2",
        "hash",
        "pc",
    )
    assert (call.call_id, call.billing_mode, call.quota_hit) == (2, "free", 1)
    assert call.cost_usd == run.cost_usd == 0.25
    assert call.tokens_out == run.tokens_out == 14
    assert (result.gate_id, result.track, result.details_json) == (4, "quality", "{}")
    assert (fallback.fb_id, fallback.reviewed_by, fallback.expires_at) == ("fb", "human", "t3")


def test_merge_request_without_database_is_denied():
    result = intent.judge_merge_check({})
    assert result["allowed"] is False
    assert "db" in result["reason"]


def test_verification_metadata(tmp_path):
    m = verifier.Measurement("settle", 1, "s", 0, 0.125)
    assert asdict(m)["duration_s"] == m.duration_s == 0.125
    assert antigaming.check_trees(tmp_path, tmp_path).verdict == "PASS"
    commands = gate.hook_commands(gate.load_profile("c5t-core"), tmp_path)
    assert any("lizard" in cmd for cmd in commands)


def test_canary_notifies_only_for_protected_children(tmp_path):
    root = tmp_path / "private"
    notifier = canary.NullNotifier()
    assert not canary.is_canary(str(tmp_path / "private2"), (root,))
    child = str(root / "note.txt")
    assert canary.is_canary(child, (root,))
    result = canary.check(
        {"tool_name": "Read", "tool_input": {"file_path": child}}, roots=(root,), notifier=notifier
    )
    assert result is not None and notifier.pending == result.event
