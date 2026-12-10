-- Migration 0049: a saved view belongs to one page, its scope: 'tasks' or 'record_type:<id>'.
-- A name is unique within its page only, so the table is rebuilt in one transaction (the unique
-- constraint changes). Existing views were all Tasks views. ALTER TABLE RENAME is avoided: it
-- re-checks every trigger in the schema and fails on databases with stale ones.

BEGIN;

CREATE TEMP TABLE saved_views_old AS SELECT id, name, state, created_at FROM saved_views;
DROP TABLE saved_views;

CREATE TABLE saved_views (
    id         TEXT PRIMARY KEY,
    scope      TEXT NOT NULL DEFAULT 'tasks',
    name       TEXT NOT NULL COLLATE NOCASE,
    state      TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (scope, name)
);
CREATE INDEX IF NOT EXISTS idx_saved_views_scope ON saved_views(scope);

INSERT INTO saved_views (id, scope, name, state, created_at)
  SELECT id, 'tasks', name, state, created_at FROM saved_views_old;
DROP TABLE saved_views_old;

COMMIT;
