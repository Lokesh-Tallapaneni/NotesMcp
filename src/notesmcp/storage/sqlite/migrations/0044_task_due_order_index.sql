-- Migration 0044: open-task lists read in due order from an index instead of sorting every match.
--
-- Tasks, Today and Upcoming sort open tasks by COALESCE(julianday(due_at), 0), id. No index held
-- that expression, so each page sorted all matching tasks in a temporary B-tree before applying
-- its limit. This index serves the order after the shared state filters (audit P2-15).

CREATE INDEX IF NOT EXISTS idx_items_task_due_order
    ON items(is_task, done, archived, is_placeholder, COALESCE(julianday(due_at), 0), id);
