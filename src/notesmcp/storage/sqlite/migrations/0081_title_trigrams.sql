-- Migration 0081: a trigram index over item titles, so a title substring search (the fallback
-- that finds "pay" in "payment", which the stemmed index misses) reads only candidate rows. It
-- narrows; the caller still checks lower(title) LIKE itself. External content: the titles stay
-- in items, and these triggers keep the index in step.
CREATE VIRTUAL TABLE IF NOT EXISTS items_search_titles USING fts5(
  title, content = 'items', content_rowid = 'rowid', tokenize = 'trigram'
);
INSERT INTO items_search_titles(items_search_titles) VALUES ('rebuild');

CREATE TRIGGER IF NOT EXISTS items_search_titles_ai AFTER INSERT ON items BEGIN
  INSERT INTO items_search_titles(rowid, title) VALUES (new.rowid, new.title);
END;

CREATE TRIGGER IF NOT EXISTS items_search_titles_ad AFTER DELETE ON items BEGIN
  INSERT INTO items_search_titles(items_search_titles, rowid, title)
  VALUES ('delete', old.rowid, old.title);
END;

CREATE TRIGGER IF NOT EXISTS items_search_titles_au AFTER UPDATE OF title ON items BEGIN
  INSERT INTO items_search_titles(items_search_titles, rowid, title)
  VALUES ('delete', old.rowid, old.title);
  INSERT INTO items_search_titles(rowid, title) VALUES (new.rowid, new.title);
END;
