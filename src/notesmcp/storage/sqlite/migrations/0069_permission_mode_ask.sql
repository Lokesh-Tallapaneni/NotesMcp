-- Migration 0069: the "ask" permission mode (a tool call the mode does not settle goes to the
-- person in the chat). SQLite cannot change a CHECK, so managed_agents is rebuilt. Migrations
-- run in a transaction, where foreign keys cannot be switched off, so dropping the table
-- cascades into its turns: their rows are kept in TEMP tables and put back after it.

CREATE TEMP TABLE _ma AS SELECT * FROM managed_agents;
CREATE TEMP TABLE _ma_status AS SELECT * FROM managed_agent_status;
CREATE TEMP TABLE _ma_turns AS SELECT * FROM agent_turns;
CREATE TEMP TABLE _ma_turn_messages AS SELECT * FROM agent_turn_messages;
CREATE TEMP TABLE _ma_turn_steps AS SELECT * FROM agent_turn_steps;

DROP TABLE managed_agents;

CREATE TABLE managed_agents (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    runtime         TEXT NOT NULL,
    workdir         TEXT NOT NULL,
    permission_mode TEXT NOT NULL CHECK (permission_mode IN ('read-only', 'edit', 'ask', 'full')),
    key_prefix      TEXT NOT NULL,
    settings        TEXT NOT NULL,
    session_ref     TEXT,
    enabled         INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    state           TEXT NOT NULL DEFAULT 'stopped',
    last_error      TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_managed_agents_name ON managed_agents(name COLLATE NOCASE);

INSERT INTO managed_agents SELECT * FROM _ma;
INSERT INTO managed_agent_status SELECT * FROM _ma_status;
INSERT INTO agent_turns SELECT * FROM _ma_turns;
INSERT INTO agent_turn_messages SELECT * FROM _ma_turn_messages;
INSERT INTO agent_turn_steps SELECT * FROM _ma_turn_steps;

DROP TABLE _ma;
DROP TABLE _ma_status;
DROP TABLE _ma_turns;
DROP TABLE _ma_turn_messages;
DROP TABLE _ma_turn_steps;
