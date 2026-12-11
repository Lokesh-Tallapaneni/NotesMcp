-- Migration 0053 (Postgres): agents this server keeps running (agent_sessions/), one row per agent, the turns
-- each one took, and the pairs whose agent-to-agent replies are paused by the loop guard. The
-- agent's API key token is a credential (source "agent-session:<id>"), encrypted with the master key.

CREATE TABLE IF NOT EXISTS managed_agents (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    runtime         TEXT NOT NULL,
    workdir         TEXT NOT NULL,
    permission_mode TEXT NOT NULL CHECK (permission_mode IN ('read-only', 'edit', 'full')),
    key_prefix      TEXT NOT NULL,
    settings        TEXT NOT NULL,
    session_ref     TEXT,
    enabled         INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    state           TEXT NOT NULL DEFAULT 'stopped',
    last_error      TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_managed_agents_name ON managed_agents (name COLLATE nocase);

CREATE TABLE IF NOT EXISTS agent_turns (
    id               TEXT PRIMARY KEY,
    agent_id         TEXT NOT NULL REFERENCES managed_agents(id) ON DELETE CASCADE,
    message_id       TEXT NOT NULL,
    peer             TEXT NOT NULL,
    attempt          INTEGER NOT NULL DEFAULT 1,
    outcome          TEXT NOT NULL DEFAULT 'working'
                     CHECK (outcome IN ('working', 'done', 'timed_out', 'failed')),
    reply_message_id TEXT,
    error            TEXT,
    started_at       TEXT NOT NULL,
    ended_at         TEXT
);
CREATE INDEX IF NOT EXISTS idx_agent_turns_agent ON agent_turns(agent_id, id);
CREATE INDEX IF NOT EXISTS idx_agent_turns_working ON agent_turns(outcome) WHERE outcome = 'working';

CREATE TABLE IF NOT EXISTS agent_pair_state (
    pair       TEXT PRIMARY KEY,
    replies    INTEGER NOT NULL DEFAULT 0,
    paused_at  TEXT
);
