-- Migration 0062 (Postgres): what an agent says it does, in one line, given when it registers. Other agents
-- and the person read it beside its name. A side table, so the migration can run again; a row
-- only while the agent has said something.
CREATE TABLE IF NOT EXISTS agent_cards (
    prefix     TEXT PRIMARY KEY REFERENCES agents(prefix) ON DELETE CASCADE,
    about      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
