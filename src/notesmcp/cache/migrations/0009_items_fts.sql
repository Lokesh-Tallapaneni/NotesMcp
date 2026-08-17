-- Migration 0009: full-text search over unified items (title + body).
--
-- External-content FTS5 table mirroring `items`, kept in sync by triggers.
-- external-content mode stores no duplicate text; the index reads the source
-- row via content_rowid. Delete/update use the special 'delete' command as
-- required for external-content tables.
--
-- Backfill: the final INSERT indexes every pre-existing row exactly once —
-- the migration runner applies each version once, so no IF-guard is needed.

CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
  title,
  body,
  content='items',
  content_rowid='rowid'
);

CREATE TRIGGER IF NOT EXISTS items_fts_ai AFTER INSERT ON items BEGIN
  INSERT INTO items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;

CREATE TRIGGER IF NOT EXISTS items_fts_ad AFTER DELETE ON items BEGIN
  INSERT INTO items_fts(items_fts, rowid, title, body)
  VALUES ('delete', old.rowid, old.title, old.body);
END;

CREATE TRIGGER IF NOT EXISTS items_fts_au AFTER UPDATE OF title, body ON items BEGIN
  INSERT INTO items_fts(items_fts, rowid, title, body)
  VALUES ('delete', old.rowid, old.title, old.body);
  INSERT INTO items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;

INSERT INTO items_fts(rowid, title, body)
  SELECT rowid, title, body FROM items;
