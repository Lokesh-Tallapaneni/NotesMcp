-- Migration 0020: named filter and grouping choices on the Tasks page.

CREATE TABLE IF NOT EXISTS saved_views (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    state      TEXT NOT NULL,
    created_at TEXT NOT NULL
);
