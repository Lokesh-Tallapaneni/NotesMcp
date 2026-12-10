-- Migration 0048: an agent key may be fenced to some projects (each read or write, sub-projects
-- included) and to a list of allowed actions. Side tables rather than new api_keys columns, so the
-- migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS).
-- api_key_limits: one row per limited key. actions is a JSON array of tool names (NULL: all its
-- scope allows); fenced = 1 keeps a key whose project rows are all gone refused, not unfenced.

CREATE TABLE IF NOT EXISTS api_key_limits (
    key_prefix TEXT NOT NULL PRIMARY KEY REFERENCES api_keys(prefix) ON DELETE CASCADE,
    actions    TEXT,
    fenced     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS api_key_projects (
    key_prefix TEXT NOT NULL REFERENCES api_keys(prefix) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    access     TEXT NOT NULL CHECK (access IN ('read', 'write')),
    PRIMARY KEY (key_prefix, project_id)
);
