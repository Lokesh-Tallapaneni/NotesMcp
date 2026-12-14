-- Migration 0051: outbound webhooks. Each webhook reads the change log after its cursor; an event
-- is queued as an attempt row and the cursor moves in the same transaction, so nothing is queued
-- twice or skipped. The attempt rows are also the call log the Settings page shows. The secret
-- that signs each delivery is a credential (source "webhook:<id>"), encrypted with the master key.

CREATE TABLE IF NOT EXISTS webhooks (
    id                   TEXT PRIMARY KEY,
    url                  TEXT NOT NULL,
    events               TEXT NOT NULL,
    project_id           TEXT REFERENCES projects(id) ON DELETE CASCADE,
    enabled              INTEGER NOT NULL DEFAULT 1,
    disabled_reason      TEXT,
    cursor               INTEGER NOT NULL DEFAULT 0,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_delivered_at    TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webhook_attempts (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    webhook_id       TEXT NOT NULL REFERENCES webhooks(id) ON DELETE CASCADE,
    delivery_id      TEXT NOT NULL,
    event            TEXT NOT NULL,
    payload          TEXT NOT NULL,
    attempt          INTEGER NOT NULL DEFAULT 0,
    next_at          TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'failed')),
    response_code    INTEGER,
    response_excerpt TEXT,
    duration_ms      INTEGER,
    at               TEXT
);
CREATE INDEX IF NOT EXISTS idx_webhook_attempts_due ON webhook_attempts(status, next_at);
CREATE INDEX IF NOT EXISTS idx_webhook_attempts_hook ON webhook_attempts(webhook_id, id);
