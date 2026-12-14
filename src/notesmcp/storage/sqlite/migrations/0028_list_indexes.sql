-- Migration 0028: indexes for the list filters and the "waiting on" check.
--
-- idx_dependencies_blocked: "is this item waiting on an open blocker?" looks dependencies up by
--   blocked_id; the primary key starts with blocker_id, so every check scanned the whole table.
-- idx_items_state: every list and badge filters on task/done/archived/placeholder. The flags sit
--   after the body in each row, so without an index a count reads every body's overflow pages.
--   The extra columns let counts and due/snooze/project filters answer from the index alone.

CREATE INDEX IF NOT EXISTS idx_dependencies_blocked ON dependencies(blocked_id, blocker_id);

CREATE INDEX IF NOT EXISTS idx_items_state
  ON items(is_task, done, archived, is_placeholder, project_id, due_at, snoozed_until, done_at);
