-- Migration 0048: an agent key may be fenced to some projects (each read or write, sub-projects
-- included) and to a list of allowed actions (tool names; NULL means all its scope allows).
-- fenced = 1 keeps a key whose fence rows are all gone refused instead of unfenced.

ALTER TABLE api_keys ADD COLUMN actions TEXT;
ALTER TABLE api_keys ADD COLUMN fenced INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS api_key_projects (
    key_prefix TEXT NOT NULL REFERENCES api_keys(prefix) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    access     TEXT NOT NULL CHECK (access IN ('read', 'write')),
    PRIMARY KEY (key_prefix, project_id)
);
