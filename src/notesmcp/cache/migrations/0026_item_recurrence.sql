-- Migration 0026: a local-only repeat rule per task, and the follow-up each completion created.

CREATE TABLE IF NOT EXISTS item_recurrence (
    item_id TEXT PRIMARY KEY,
    rule    TEXT NOT NULL,
    set_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS item_recurrence_spawn (
    item_id TEXT PRIMARY KEY,
    next_id TEXT NOT NULL,
    at      TEXT NOT NULL
);
