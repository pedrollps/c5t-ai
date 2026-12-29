-- 004_intents: F0.4 hypothesis-before-edit gate.
-- ChangeIntent is append-audited; status only moves forward.

CREATE TABLE IF NOT EXISTS change_intents (
  intent_id     TEXT PRIMARY KEY,
  created_at    TEXT NOT NULL,
  kind          TEXT NOT NULL
                CHECK (kind IN ('fix','physics','perf','feature','refactor','chore','spike')),
  title         TEXT NOT NULL,
  hypothesis    TEXT NOT NULL DEFAULT '',
  evidence      TEXT NOT NULL DEFAULT '',
  metric_name   TEXT NOT NULL DEFAULT '',
  metric_unit   TEXT NOT NULL DEFAULT '',
  baseline      TEXT NOT NULL DEFAULT '',
  target        TEXT NOT NULL DEFAULT '',
  comparator    TEXT NOT NULL DEFAULT '',
  method        TEXT NOT NULL DEFAULT '',
  scope_json    TEXT NOT NULL,
  tests_json    TEXT NOT NULL DEFAULT '[]',
  risk          TEXT NOT NULL DEFAULT 'low'
                CHECK (risk IN ('low','medium','high')),
  status        TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open','verified','failed','superseded')),
  verified_at   TEXT,
  detail        TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS change_intent_events (
  event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  intent_id   TEXT NOT NULL REFERENCES change_intents(intent_id) ON DELETE CASCADE,
  ts          TEXT NOT NULL,
  action      TEXT NOT NULL,
  detail      TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_change_intents_status ON change_intents(status);
CREATE INDEX IF NOT EXISTS idx_change_intent_events_intent
  ON change_intent_events(intent_id);

CREATE TRIGGER IF NOT EXISTS change_intent_events_no_update
BEFORE UPDATE ON change_intent_events
BEGIN
  SELECT RAISE(ABORT, 'intent events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS change_intent_events_no_delete
BEFORE DELETE ON change_intent_events
BEGIN
  SELECT RAISE(ABORT, 'intent events are append-only');
END;
