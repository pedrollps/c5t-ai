ALTER TABLE change_intents ADD COLUMN base_sha TEXT NOT NULL DEFAULT '';
ALTER TABLE change_intents ADD COLUMN scope_sha TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_change_intents_scope_sha ON change_intents(scope_sha);
