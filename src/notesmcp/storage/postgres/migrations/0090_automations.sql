-- Migration 0090: automations. A channel is a destination a person sets up once (method, URL,
-- headers and body as templates, and secrets kept as credentials, source "automation-channel:<id>",
-- encrypted with the master key). An automation reads the change log after its cursor, keeps the
-- events its trigger and conditions match, renders its message and queues a run per event; the
-- runs are also its history. Only an enabled automation holds change-log rows back from pruning,
-- and turning one on starts it from the end of the log.

CREATE TABLE IF NOT EXISTS automation_channels (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    preset               TEXT NOT NULL,
    method               TEXT NOT NULL,
    url                  TEXT NOT NULL,
    headers              TEXT NOT NULL DEFAULT '{}',
    content_type         TEXT NOT NULL,
    body                 TEXT NOT NULL,
    sign                 INTEGER NOT NULL DEFAULT 0 CHECK (sign IN (0, 1)),
    secret_names         TEXT NOT NULL DEFAULT '[]',
    enabled              INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    disabled_reason      TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_delivered_at    TEXT,
    -- Bumped by every save (secrets too): a queued run sends only to the channel it was made for.
    generation           INTEGER NOT NULL DEFAULT 0,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automations (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    enabled     INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    events      TEXT NOT NULL,
    conditions  TEXT NOT NULL DEFAULT '{}',
    message     TEXT NOT NULL,
    channel_id  TEXT NOT NULL REFERENCES automation_channels (id) ON DELETE CASCADE,
    per_minute  INTEGER NOT NULL DEFAULT 20,
    cursor      BIGINT NOT NULL DEFAULT 0,
    -- Set once it is first turned on: only a person's admin key removes it (and its history) then.
    ever_enabled INTEGER NOT NULL DEFAULT 0 CHECK (ever_enabled IN (0, 1)),
    disabled_reason TEXT,
    created_by  TEXT NOT NULL,
    updated_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_automations_channel ON automations (channel_id);

CREATE TABLE IF NOT EXISTS automation_runs (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    automation_id    TEXT NOT NULL REFERENCES automations (id) ON DELETE CASCADE,
    channel_id       TEXT NOT NULL REFERENCES automation_channels (id) ON DELETE CASCADE,
    delivery_id      TEXT NOT NULL,
    event            TEXT NOT NULL,
    item_id          TEXT,
    request          TEXT NOT NULL,
    attempt          INTEGER NOT NULL DEFAULT 0,
    next_at          TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'failed')),
    response_code    INTEGER,
    response_excerpt TEXT,
    failure          TEXT,
    duration_ms      INTEGER,
    queued_at        TEXT NOT NULL,
    at               TEXT
);
CREATE INDEX IF NOT EXISTS idx_automation_runs_due ON automation_runs (status, next_at);
CREATE INDEX IF NOT EXISTS idx_automation_runs_automation ON automation_runs (automation_id, id);
-- The burst count reads one automation's runs of the last minute.
CREATE INDEX IF NOT EXISTS idx_automation_runs_queued ON automation_runs (automation_id, queued_at);
