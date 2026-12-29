-- 002_decisions: F1 decision contract.
-- APPEND-ONLY decision_events; all status changes are auditable.

CREATE TABLE IF NOT EXISTS decisions (
  decision_id       TEXT PRIMARY KEY,
  project           TEXT NOT NULL,
  title             TEXT NOT NULL,
  question          TEXT NOT NULL,
  status            TEXT NOT NULL DEFAULT 'PROPOSED'
                    CHECK (status IN ('PROPOSED','READY','DECIDED','SUPERSEDED')),
  chosen_option_id  TEXT,
  adr_path          TEXT,
  rationale         TEXT NOT NULL DEFAULT '',
  created_at        TEXT NOT NULL,
  updated_at        TEXT NOT NULL,
  decided_at        TEXT,
  decided_by        TEXT,
  presence_receipt_id TEXT,
  data_class        TEXT NOT NULL DEFAULT 'INTERNAL'
                    CHECK (data_class IN ('PUBLIC','INTERNAL','CONFIDENTIAL','SECRET')),
  context_json      TEXT NOT NULL DEFAULT '{}',
  CHECK (status != 'DECIDED' OR (
    chosen_option_id IS NOT NULL
    AND decided_at IS NOT NULL
    AND length(trim(rationale)) > 0
  ))
);

CREATE TABLE IF NOT EXISTS options (
  option_id    TEXT PRIMARY KEY,
  decision_id  TEXT NOT NULL REFERENCES decisions(decision_id) ON DELETE CASCADE,
  label        TEXT NOT NULL,
  summary      TEXT NOT NULL,
  tradeoffs    TEXT NOT NULL DEFAULT '',
  rank         INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  UNIQUE (decision_id, label),
  UNIQUE (option_id, decision_id)
);

CREATE TABLE IF NOT EXISTS assumptions (
  assumption_id  TEXT PRIMARY KEY,
  decision_id    TEXT NOT NULL REFERENCES decisions(decision_id) ON DELETE CASCADE,
  name           TEXT NOT NULL,
  value          TEXT NOT NULL,
  unit           TEXT NOT NULL DEFAULT '',
  source         TEXT NOT NULL,
  confidence     TEXT NOT NULL
                 CHECK (confidence IN ('COMPUTED','CITED','ESTIMATED')),
  validated      INTEGER NOT NULL DEFAULT 0 CHECK (validated IN (0,1)),
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (decision_id, name)
);

CREATE TABLE IF NOT EXISTS evidence (
  evidence_id    TEXT PRIMARY KEY,
  decision_id    TEXT NOT NULL REFERENCES decisions(decision_id) ON DELETE CASCADE,
  assumption_id  TEXT REFERENCES assumptions(assumption_id) ON DELETE SET NULL,
  kind           TEXT NOT NULL CHECK (kind IN ('COMPUTED','CITED','ESTIMATED')),
  summary        TEXT NOT NULL,
  value_json     TEXT NOT NULL DEFAULT '{}',
  run_id         TEXT REFERENCES runs(run_id),
  path           TEXT,
  created_at     TEXT NOT NULL,
  CHECK (kind != 'COMPUTED' OR run_id IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS decision_events (
  event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  decision_id   TEXT NOT NULL REFERENCES decisions(decision_id) ON DELETE CASCADE,
  ts            TEXT NOT NULL,
  from_status   TEXT NOT NULL,
  to_status     TEXT NOT NULL,
  actor_kind    TEXT NOT NULL CHECK (actor_kind IN ('human','agent','system')),
  actor_id      TEXT NOT NULL,
  source        TEXT NOT NULL DEFAULT 'service',
  session_id    TEXT NOT NULL DEFAULT '',
  reason        TEXT NOT NULL DEFAULT '',
  payload_json  TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_decisions_status ON decisions(status);
CREATE INDEX IF NOT EXISTS idx_options_decision ON options(decision_id);
CREATE INDEX IF NOT EXISTS idx_assumptions_decision ON assumptions(decision_id);
CREATE INDEX IF NOT EXISTS idx_evidence_decision ON evidence(decision_id);
CREATE INDEX IF NOT EXISTS idx_decision_events_decision ON decision_events(decision_id);

CREATE TRIGGER IF NOT EXISTS decision_events_no_update
BEFORE UPDATE ON decision_events
BEGIN
  SELECT RAISE(ABORT, 'decision events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS decision_events_no_delete
BEFORE DELETE ON decision_events
BEGIN
  SELECT RAISE(ABORT, 'decision events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS decisions_no_update_after_decided
BEFORE UPDATE ON decisions
WHEN OLD.status = 'DECIDED'
BEGIN
  SELECT RAISE(ABORT, 'decided decisions are immutable');
END;
