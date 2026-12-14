-- Migration 0037: the records each type currently breaks, and a log of rejected record writes.

CREATE TABLE IF NOT EXISTS record_violations (
    record_id   TEXT PRIMARY KEY REFERENCES records (id) ON DELETE CASCADE,
    type_id     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    errors_json TEXT NOT NULL,
    detected_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_record_violations_type ON record_violations (type_id);

CREATE TABLE IF NOT EXISTS record_failures (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL,
    type_name    TEXT NOT NULL,
    signature    TEXT NOT NULL,
    author       TEXT NOT NULL,
    actor_kind   TEXT NOT NULL,
    errors_json  TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    count        INTEGER NOT NULL DEFAULT 1,
    first_at     TEXT NOT NULL,
    last_at      TEXT NOT NULL
);

-- The same mistake by the same caller is one entry with a count.
CREATE UNIQUE INDEX IF NOT EXISTS idx_record_failures_same
    ON record_failures (project_id, type_name, signature, author);
CREATE INDEX IF NOT EXISTS idx_record_failures_recent ON record_failures (project_id, last_at);
