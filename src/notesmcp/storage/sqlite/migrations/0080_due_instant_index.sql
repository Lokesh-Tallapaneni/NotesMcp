-- Migration 0080: an index on the instant of due_at, so overdue, due-before and due-after filters
-- (instant(due_at) compared with a UTC boundary) read only the matching rows.
CREATE INDEX IF NOT EXISTS idx_items_due_instant ON items(julianday(due_at));
