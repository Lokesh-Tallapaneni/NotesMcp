-- Migration 0010: parent/child hierarchy, provider-owned dependency edges, unsynced placeholders.
--
-- parent_item_id: single parent (every provider models hierarchy as a tree). No FK so a parent
--   can be removed without cascading to children; readers treat a missing parent as a root.
-- is_placeholder: row created for a referenced-but-unsynced upstream item (e.g. another team's
--   epic). The real sync upserts the same (source, external_id) row and clears the flag.
-- origin: 'user' for hand-made edges, otherwise the source name that owns the edge, so a sync
--   replaces only its own edges and never deletes ones the user added.

ALTER TABLE items ADD COLUMN parent_item_id TEXT;
ALTER TABLE items ADD COLUMN is_placeholder INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_items_parent ON items(parent_item_id);

ALTER TABLE dependencies ADD COLUMN origin TEXT NOT NULL DEFAULT 'user';
ALTER TABLE item_links ADD COLUMN origin TEXT NOT NULL DEFAULT 'user';
