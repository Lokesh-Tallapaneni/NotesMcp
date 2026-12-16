-- Migration 0068 (Postgres): chats the person paused, as against paused by the reply limit. A side
-- table, so the migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS); a row exists
-- only while agent_chats.paused_at is set by the person.
CREATE TABLE IF NOT EXISTS agent_chat_paused_by_you (
    chat_id TEXT PRIMARY KEY REFERENCES agent_chats (id) ON DELETE CASCADE,
    at      TEXT NOT NULL
);
