-- Migration 0052: the insertion order of agent messages as data, so the inbox cursor does not
-- read SQLite's rowid (Postgres has none). A side table rather than a new column, so the
-- migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS).
CREATE TABLE IF NOT EXISTS agent_message_order (
    message_id TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL UNIQUE
);
INSERT INTO agent_message_order (message_id, seq)
SELECT id, rowid FROM agent_messages WHERE TRUE
ON CONFLICT DO NOTHING;
