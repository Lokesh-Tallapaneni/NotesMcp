-- Migration 0018: a target date per project and status updates posted on it.

CREATE TABLE IF NOT EXISTS project_targets (
    project_id TEXT PRIMARY KEY,
    target_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_updates (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    author     TEXT NOT NULL,
    body       TEXT NOT NULL,
    health     TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_project_updates_project ON project_updates (project_id, created_at);
