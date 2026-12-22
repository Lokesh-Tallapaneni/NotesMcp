-- Migration 0079: item_tags by tag. Its key leads with the item, so counting one tag's items
-- (each tag write answers its count) and deleting a tag (the cascade) read the whole table.
CREATE INDEX IF NOT EXISTS idx_item_tags_tag ON item_tags (tag_id, item_id);
