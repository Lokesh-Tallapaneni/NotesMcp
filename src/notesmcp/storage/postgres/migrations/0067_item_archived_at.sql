-- Migration 0067 (Postgres): when each archived item was archived, so the Archive page and the retention
-- purge count from the archiving, not from the last edit. A side table, so the migration can run
-- again (SQLite has no ADD COLUMN IF NOT EXISTS); items archived before it count from their last
-- change, the best date there is.
CREATE TABLE IF NOT EXISTS item_archived_at (
    item_id TEXT PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_item_archived_at_at ON item_archived_at (at);
INSERT INTO item_archived_at (item_id, at)
SELECT id, updated_at FROM items WHERE archived = 1
ON CONFLICT (item_id) DO NOTHING;
