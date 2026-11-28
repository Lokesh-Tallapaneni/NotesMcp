-- Migration 0031: "newest first" lists read a few rows in index order instead of sorting all.
--
-- Lists sort by (updated_at, id) or (created_at, id), id breaking ties so paging is stable. The
-- old updated_at index lacked id, and there was none on created_at, so recent activity, the Notes
-- list and the unsorted-tasks list sorted every matching row (bodies included) to return 30.
-- idx_items_snoozed serves "back from snooze today", which filters on julianday(snoozed_until)
-- and otherwise walks every row (now in updated_at order, through the index above).

DROP INDEX IF EXISTS items_updated_at_desc;
CREATE INDEX IF NOT EXISTS idx_items_updated ON items(updated_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_items_created ON items(created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_items_snoozed ON items(julianday(snoozed_until));
