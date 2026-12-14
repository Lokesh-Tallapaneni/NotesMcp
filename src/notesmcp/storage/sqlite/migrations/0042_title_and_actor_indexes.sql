-- Resolving [[links]] looks items up by title without regard to case, and the agent roster reads
-- each actor's latest change; both scanned a whole table before these (CACHE-016).
CREATE INDEX IF NOT EXISTS idx_items_title_nocase
  ON items (title COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_item_changes_actor
  ON item_changes (actor_prefix, id);
