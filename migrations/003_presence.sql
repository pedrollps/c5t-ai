-- 003_presence: receipts for the Windows presence gate.
-- F0.1 stub: only the presence module writes here; F1 replaces the writer with
-- the real Windows presence check. A receipt is single-use and bound to the
-- decision + chosen option.

CREATE TABLE IF NOT EXISTS presence_receipts (
  receipt_id          TEXT PRIMARY KEY,
  decision_id         TEXT NOT NULL REFERENCES decisions(decision_id) ON DELETE CASCADE,
  option_id           TEXT NOT NULL,
  decision_hash       TEXT NOT NULL,
  actor_id            TEXT NOT NULL,
  target_status       TEXT NOT NULL DEFAULT 'DECIDED' CHECK (target_status = 'DECIDED'),
  verification_method TEXT NOT NULL DEFAULT 'stub_f01'
                      CHECK (verification_method IN ('stub_f01','windows_hello','external_process')),
  nonce               TEXT NOT NULL UNIQUE,
  metadata_json       TEXT NOT NULL DEFAULT '{}',
  created_at          TEXT NOT NULL,
  expires_at          TEXT NOT NULL,
  used_at             TEXT,
  FOREIGN KEY (option_id, decision_id) REFERENCES options(option_id, decision_id)
    ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_presence_decision ON presence_receipts(decision_id);
CREATE INDEX IF NOT EXISTS idx_presence_unused ON presence_receipts(used_at);

CREATE TRIGGER IF NOT EXISTS presence_receipts_only_consume
BEFORE UPDATE ON presence_receipts
WHEN NEW.receipt_id IS NOT OLD.receipt_id
  OR NEW.decision_id IS NOT OLD.decision_id
  OR NEW.option_id IS NOT OLD.option_id
  OR NEW.decision_hash IS NOT OLD.decision_hash
  OR NEW.actor_id IS NOT OLD.actor_id
  OR NEW.target_status IS NOT OLD.target_status
  OR NEW.verification_method IS NOT OLD.verification_method
  OR NEW.nonce IS NOT OLD.nonce
  OR NEW.created_at IS NOT OLD.created_at
  OR NEW.expires_at IS NOT OLD.expires_at
BEGIN
  SELECT RAISE(ABORT, 'presence receipt is immutable except used_at');
END;

CREATE TRIGGER IF NOT EXISTS presence_receipts_no_delete
BEFORE DELETE ON presence_receipts
BEGIN
  SELECT RAISE(ABORT, 'presence receipts are append-only');
END;
