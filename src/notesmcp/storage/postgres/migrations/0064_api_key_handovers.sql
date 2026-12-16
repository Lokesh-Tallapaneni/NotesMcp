-- Migration 0064 (Postgres): a key made to replace another. The old key keeps working until the new
-- one is first used, so a replacement whose setup text never reached the client disconnects
-- nothing.
CREATE TABLE IF NOT EXISTS api_key_handovers (
    prefix      TEXT PRIMARY KEY REFERENCES api_keys(prefix) ON DELETE CASCADE,
    replaces    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_key_handovers_replaces ON api_key_handovers(replaces);
