-- 001_init: C5T operational schema.
-- SQLite stores operational state only; code and plans live in git.

CREATE TABLE IF NOT EXISTS plans (
  plan_id      TEXT PRIMARY KEY,
  project      TEXT NOT NULL,
  status       TEXT NOT NULL,
  spec_path    TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  approved_at  TEXT
);

CREATE TABLE IF NOT EXISTS runs (
  run_id       TEXT PRIMARY KEY,
  ts_start     TEXT NOT NULL,
  ts_end       TEXT,
  project      TEXT NOT NULL,
  mode         TEXT NOT NULL,
  harness      TEXT NOT NULL,
  model        TEXT NOT NULL,
  status       TEXT NOT NULL,
  plan_id      TEXT REFERENCES plans(plan_id),
  worktree     TEXT,
  commit_sha   TEXT,
  host         TEXT NOT NULL,
  data_class   TEXT NOT NULL DEFAULT 'INTERNAL'
               CHECK (data_class IN ('PUBLIC','INTERNAL','CONFIDENTIAL','SECRET')),
  cost_usd     REAL NOT NULL DEFAULT 0.0,
  tokens_in    INTEGER NOT NULL DEFAULT 0,
  tokens_out   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
  event_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id       TEXT REFERENCES runs(run_id),
  ts           TEXT NOT NULL,
  kind         TEXT NOT NULL,
  actor        TEXT NOT NULL,
  data_class   TEXT NOT NULL DEFAULT 'INTERNAL'
               CHECK (data_class IN ('PUBLIC','INTERNAL','CONFIDENTIAL','SECRET')),
  payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS grants (
  grant_id     TEXT PRIMARY KEY,
  ts           TEXT NOT NULL,
  run_id       TEXT REFERENCES runs(run_id),
  project      TEXT NOT NULL,
  tier         TEXT NOT NULL CHECK (tier IN ('T1','T2')),
  action_hash  TEXT NOT NULL,
  nonce        TEXT NOT NULL UNIQUE,
  ttl_s        INTEGER NOT NULL,
  state        TEXT NOT NULL DEFAULT 'pending'
               CHECK (state IN ('pending','approved','denied','expired','consumed')),
  approved_by  TEXT,
  approved_at  TEXT,
  channel      TEXT,
  reason       TEXT
);

CREATE TABLE IF NOT EXISTS llm_calls (
  call_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id       TEXT REFERENCES runs(run_id),
  ts           TEXT NOT NULL,
  provider     TEXT NOT NULL,
  model        TEXT NOT NULL,
  billing_mode TEXT NOT NULL
               CHECK (billing_mode IN ('local','subscription','paid_api')),
  data_class   TEXT NOT NULL DEFAULT 'INTERNAL'
               CHECK (data_class IN ('PUBLIC','INTERNAL','CONFIDENTIAL','SECRET')),
  tokens_in    INTEGER NOT NULL DEFAULT 0,
  tokens_out   INTEGER NOT NULL DEFAULT 0,
  cost_usd     REAL NOT NULL DEFAULT 0.0,
  quota_hit    INTEGER NOT NULL DEFAULT 0 CHECK (quota_hit IN (0,1))
);

CREATE TABLE IF NOT EXISTS gate_results (
  gate_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id       TEXT REFERENCES runs(run_id),
  ts           TEXT NOT NULL,
  gate         TEXT NOT NULL,
  track        TEXT NOT NULL CHECK (track IN ('code_health','physics_validity')),
  passed       INTEGER NOT NULL CHECK (passed IN (0,1)),
  value        REAL,
  threshold    REAL,
  details_json TEXT
);

CREATE TABLE IF NOT EXISTS fallbacks (
  fb_id        TEXT PRIMARY KEY,
  created_at   TEXT NOT NULL,
  reason       TEXT NOT NULL,
  reviewed_by  TEXT,
  approved_by  TEXT,
  expires_at   TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
  doc_id      UNINDEXED,
  source_path,
  title,
  body,
  data_class  UNINDEXED,
  tokenize = 'unicode61 remove_diacritics 2'
);

CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS idx_grants_state ON grants(state);
CREATE INDEX IF NOT EXISTS idx_llm_calls_run ON llm_calls(run_id);
CREATE INDEX IF NOT EXISTS idx_gate_results_run ON gate_results(run_id);

CREATE TRIGGER IF NOT EXISTS events_no_update
BEFORE UPDATE ON events
BEGIN
  SELECT RAISE(ABORT, 'events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS events_no_delete
BEFORE DELETE ON events
BEGIN
  SELECT RAISE(ABORT, 'events are append-only');
END;
