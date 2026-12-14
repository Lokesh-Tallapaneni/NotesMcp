-- Migration 0059 (Postgres): when a managed agent entered its state (to explain a slow start) and,
-- while it waits out a usage limit, when it picks up again. A side table, so the migration can
-- run again (SQLite has no ADD COLUMN IF NOT EXISTS).
CREATE TABLE IF NOT EXISTS managed_agent_status (
    agent_id    TEXT PRIMARY KEY REFERENCES managed_agents(id) ON DELETE CASCADE,
    state_since TEXT NOT NULL,
    resume_at   TEXT
);
