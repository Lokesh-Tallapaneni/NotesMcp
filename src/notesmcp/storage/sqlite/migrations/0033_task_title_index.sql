-- Migration 0033: the Tasks text search reads titles from an index, not from whole item rows.
--
-- A search runs the same title match for the page, the total and each tab count. Without an index
-- that covers the lower-cased title, every one of those queries read full rows (bodies included):
-- about 55 ms each at 15,000 tasks. This index holds exactly what the match needs, so each reads
-- the index alone (about 10 ms) and only the few matching rows are fetched.

CREATE INDEX IF NOT EXISTS idx_items_task_title
    ON items(is_task, done, archived, is_placeholder, project_id, lower(title), id);
