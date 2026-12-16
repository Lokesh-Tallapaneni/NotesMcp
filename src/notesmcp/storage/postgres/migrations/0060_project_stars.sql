-- Migration 0060 (Postgres): projects the person starred. Starred projects are the sidebar's list and the
-- phone Menu's, in the order they were starred. Local to this server, like project_targets.
CREATE TABLE IF NOT EXISTS project_stars (
    project_id TEXT PRIMARY KEY,
    starred_at TEXT NOT NULL
);
