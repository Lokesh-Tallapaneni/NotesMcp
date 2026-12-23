-- Migration 0084: julianday() now reads text that only looks like a date (31 February) as no
-- date instead of raising (functions.sql), so the indexes over it are rebuilt with its new
-- answers. The Tasks title index holds lower(title), the expression the title search uses, so
-- Postgres reads it from the index as SQLite does; title COLLATE nocase served no query.
REINDEX INDEX idx_items_snoozed;
REINDEX INDEX idx_items_task_due_order;
REINDEX INDEX idx_items_due_instant;
DROP INDEX IF EXISTS idx_items_task_title;
CREATE INDEX idx_items_task_title
    ON items (is_task, done, archived, is_placeholder, project_id, lower(title), id);
