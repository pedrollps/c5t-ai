CREATE INDEX IF NOT EXISTS idx_schema_migrations_identity ON schema_migrations(name, sha256);
