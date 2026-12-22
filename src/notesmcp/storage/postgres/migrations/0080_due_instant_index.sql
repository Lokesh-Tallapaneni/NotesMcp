-- Migration 0080: julianday() is immutable now (functions.sql), so the due and snooze indexes hold
-- the same instants the queries compare, as on SQLite; before, they held the raw text and the
-- filters read every row.
DROP INDEX IF EXISTS idx_items_snoozed;
CREATE INDEX idx_items_snoozed ON items (julianday(snoozed_until));
DROP INDEX IF EXISTS idx_items_task_due_order;
CREATE INDEX idx_items_task_due_order
    ON items (is_task, done, archived, is_placeholder, COALESCE(julianday(due_at), 0), id);
CREATE INDEX IF NOT EXISTS idx_items_due_instant ON items (julianday(due_at));
