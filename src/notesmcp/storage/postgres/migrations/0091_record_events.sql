-- Migration 0091 (Postgres): automations and webhooks react to records. record_events is the log they
-- read, as item_changes is for items: one row per change to a record, kept apart from the
-- record's History (record_changes), which drops old rows on write and goes with the record. A
-- row names its type and project and outlives its record; a delete keeps the last values
-- (data_json) until every reader has passed it. Each reader has a second cursor for this log. Side
-- tables, not new columns, so the migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS record_events (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    record_id  TEXT NOT NULL,
    type_id    TEXT NOT NULL,
    project_id TEXT NOT NULL,
    op         TEXT NOT NULL,
    actor      TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    diff_json  TEXT,
    data_json  TEXT,
    at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_record_events_record ON record_events (record_id, id);
CREATE INDEX IF NOT EXISTS idx_record_events_at ON record_events (at);
-- Each event read looks up whether its record was deleted since.
CREATE INDEX IF NOT EXISTS idx_record_events_deleted ON record_events (record_id) WHERE op = 'delete';

-- What each record's History still holds, so "Last 7 days" has something to look at.
INSERT INTO record_events (record_id, type_id, project_id, op, actor, actor_kind, diff_json, at)
SELECT c.record_id, r.type_id, r.project_id, c.op, c.actor, c.actor_kind, c.diff_json, c.at
FROM record_changes c JOIN records r ON r.id = c.record_id
WHERE NOT EXISTS (SELECT 1 FROM record_events)
ORDER BY c.id;

-- A webhook's joined conditions and its cursor in record_events.
CREATE TABLE IF NOT EXISTS webhook_rules (
    webhook_id    TEXT PRIMARY KEY REFERENCES webhooks (id) ON DELETE CASCADE,
    conditions    TEXT NOT NULL DEFAULT '{}',
    record_cursor BIGINT NOT NULL DEFAULT 0
);
INSERT INTO webhook_rules (webhook_id, record_cursor)
SELECT id, (SELECT COALESCE(MAX(id), 0) FROM record_events) FROM webhooks WHERE true
ON CONFLICT (webhook_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS automation_record_cursors (
    automation_id TEXT PRIMARY KEY REFERENCES automations (id) ON DELETE CASCADE,
    cursor        BIGINT NOT NULL DEFAULT 0
);
INSERT INTO automation_record_cursors (automation_id, cursor)
SELECT id, (SELECT COALESCE(MAX(id), 0) FROM record_events) FROM automations WHERE true
ON CONFLICT (automation_id) DO NOTHING;

-- Which record a run is about: its rendered text is erased once the record is deleted for good.
CREATE TABLE IF NOT EXISTS automation_run_records (
    run_id    BIGINT PRIMARY KEY REFERENCES automation_runs (id) ON DELETE CASCADE,
    record_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_automation_run_records_record ON automation_run_records (record_id);

-- And which record a webhook delivery is about, for the same reason.
CREATE TABLE IF NOT EXISTS webhook_attempt_records (
    attempt_id BIGINT PRIMARY KEY REFERENCES webhook_attempts (id) ON DELETE CASCADE,
    record_id  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webhook_attempt_records_record
    ON webhook_attempt_records (record_id);
