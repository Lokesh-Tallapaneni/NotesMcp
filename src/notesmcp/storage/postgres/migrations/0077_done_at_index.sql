-- Migration 0077: an index on done_at, so the activity day counts and "completed since" read
-- only the days asked for. done_at is stored as UTC text and compared as text.
CREATE INDEX IF NOT EXISTS idx_items_done_at ON items (done_at);
