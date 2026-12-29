-- 007_canceled_status: allow canceled and record the intent branch.
-- Rebuild is required because SQLite cannot alter a CHECK constraint in place.
-- The runner disables foreign keys outside the transaction and runs
-- foreign_key_check before COMMIT for this migration.

CREATE TABLE change_intents_007 (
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
                CHECK (status IN ('open','verified','failed','superseded','canceled')),
  verified_at   TEXT,
  detail        TEXT NOT NULL DEFAULT '',
  base_sha      TEXT NOT NULL DEFAULT '',
  scope_sha     TEXT NOT NULL DEFAULT '',
  branch        TEXT NOT NULL DEFAULT ''
);

INSERT INTO change_intents_007 (
  intent_id, created_at, kind, title, hypothesis, evidence, metric_name,
  metric_unit, baseline, target, comparator, method, scope_json, tests_json,
  risk, status, verified_at, detail, base_sha, scope_sha, branch
)
SELECT
  intent_id, created_at, kind, title, hypothesis, evidence, metric_name,
  metric_unit, baseline, target, comparator, method, scope_json, tests_json,
  risk, status, verified_at, detail, base_sha, scope_sha, ''
FROM change_intents;

DROP TABLE change_intents;
ALTER TABLE change_intents_007 RENAME TO change_intents;
CREATE INDEX IF NOT EXISTS idx_change_intents_status ON change_intents(status);
CREATE INDEX IF NOT EXISTS idx_change_intents_scope_sha ON change_intents(scope_sha);
CREATE INDEX IF NOT EXISTS idx_change_intents_branch ON change_intents(branch);
