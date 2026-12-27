-- Migration 0093: automations that ask an agent. automation_agents says which agent, how a run
-- starts and in which conversation; the automation's message is then the prompt. Each matching
-- event is a row of automation_agent_runs, the queue and the history.
-- An automation has a channel or an agent, so channel_id may now be empty. SQLite cannot drop a
-- NOT NULL, so the table is made again.
-- rebuild
-- A rename would check every trigger of the database, so the rows go through a copy instead.
CREATE TABLE automations_copy AS SELECT * FROM automations;
DROP TABLE automations;
CREATE TABLE automations (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    enabled     INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    events      TEXT NOT NULL,
    conditions  TEXT NOT NULL DEFAULT '{}',
    message     TEXT NOT NULL,
    channel_id  TEXT REFERENCES automation_channels(id) ON DELETE CASCADE,
    per_minute  INTEGER NOT NULL DEFAULT 20,
    cursor      INTEGER NOT NULL DEFAULT 0,
    ever_enabled INTEGER NOT NULL DEFAULT 0 CHECK (ever_enabled IN (0, 1)),
    disabled_reason TEXT,
    created_by  TEXT NOT NULL,
    updated_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
INSERT INTO automations (id, name, enabled, events, conditions, message, channel_id, per_minute,
    cursor, ever_enabled, disabled_reason, created_by, updated_by, created_at, updated_at)
SELECT id, name, enabled, events, conditions, message, channel_id, per_minute,
    cursor, ever_enabled, disabled_reason, created_by, updated_by, created_at, updated_at
FROM automations_copy;
DROP TABLE automations_copy;
CREATE INDEX IF NOT EXISTS idx_automations_channel ON automations(channel_id);

CREATE TABLE IF NOT EXISTS automation_agents (
    automation_id TEXT PRIMARY KEY REFERENCES automations(id) ON DELETE CASCADE,
    -- No foreign key: a deleted agent turns the automation off, which still says which it was.
    agent_id      TEXT NOT NULL,
    agent_name    TEXT NOT NULL,
    start_mode    TEXT NOT NULL CHECK (start_mode IN ('ask', 'auto')),
    chat_mode     TEXT NOT NULL CHECK (chat_mode IN ('new', 'one')),
    per_hour      INTEGER NOT NULL DEFAULT 10
);

-- waiting: for the person's Run or Skip. queued: started as soon as its limits allow.
CREATE TABLE IF NOT EXISTS automation_agent_runs (
    id            TEXT PRIMARY KEY,
    automation_id TEXT NOT NULL REFERENCES automations(id) ON DELETE CASCADE,
    agent_id      TEXT NOT NULL,
    agent_name    TEXT NOT NULL,
    agent_prefix  TEXT NOT NULL,
    event         TEXT NOT NULL,
    item_id       TEXT,
    record_id     TEXT,
    title         TEXT NOT NULL,
    prompt        TEXT NOT NULL,
    about         TEXT NOT NULL,
    status        TEXT NOT NULL
                  CHECK (status IN ('waiting', 'queued', 'working', 'done', 'skipped', 'failed')),
    reason        TEXT,
    by_person     INTEGER NOT NULL DEFAULT 0 CHECK (by_person IN (0, 1)),
    chat_id       TEXT,
    message_id    TEXT,
    queued_at     TEXT NOT NULL,
    started_at    TEXT,
    ended_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_automation_agent_runs_status ON automation_agent_runs(status, id);
CREATE INDEX IF NOT EXISTS idx_automation_agent_runs_automation
    ON automation_agent_runs(automation_id, id);
CREATE INDEX IF NOT EXISTS idx_automation_agent_runs_message ON automation_agent_runs(message_id);
CREATE INDEX IF NOT EXISTS idx_automation_agent_runs_item ON automation_agent_runs(item_id);
CREATE INDEX IF NOT EXISTS idx_automation_agent_runs_chat ON automation_agent_runs(chat_id);
CREATE INDEX IF NOT EXISTS idx_automation_agent_runs_started ON automation_agent_runs(started_at);

-- The conversations runs happen in: listed under Runs, not among the agent's own. Once the
-- automation is gone they are ordinary conversations again.
CREATE TABLE IF NOT EXISTS automation_chats (
    chat_id       TEXT PRIMARY KEY REFERENCES agent_chats(id) ON DELETE CASCADE,
    automation_id TEXT NOT NULL REFERENCES automations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_automation_chats_automation ON automation_chats(automation_id);

-- Which messages were runs' prompts. It outlives a run whose item or automation is deleted while
-- the agent works, so what the agent then changes still starts no other run and the hourly limit
-- still counts it. No foreign keys for that reason; rows go with the runs' own 90 days.
CREATE TABLE IF NOT EXISTS automation_run_prompts (
    message_id    TEXT PRIMARY KEY,
    automation_id TEXT NOT NULL,
    sent_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_automation_run_prompts_automation
    ON automation_run_prompts(automation_id, sent_at);
-- What an agent wrote to others while it worked on a run.
CREATE INDEX IF NOT EXISTS idx_agent_messages_sender ON agent_messages(from_prefix, created_at);
