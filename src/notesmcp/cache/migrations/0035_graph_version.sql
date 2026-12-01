-- Migration 0035: a counter that moves only when the relationship graph's inputs change.
--
-- The relationship views are cached and rebuilt when the database changed. "Changed" used to mean
-- any write at all, including stamping a key's last use on every API call. The counter moves
-- only for the item columns the graph reads and for dependency edges, and it lives in the
-- database, so another connection's writes move it too.

CREATE TABLE IF NOT EXISTS graph_version (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  n  INTEGER NOT NULL
);
INSERT OR IGNORE INTO graph_version (id, n) VALUES (1, 0);

CREATE TRIGGER IF NOT EXISTS graph_version_items_ai AFTER INSERT ON items BEGIN
  UPDATE graph_version SET n = n + 1;
END;

CREATE TRIGGER IF NOT EXISTS graph_version_items_ad AFTER DELETE ON items BEGIN
  UPDATE graph_version SET n = n + 1;
END;

CREATE TRIGGER IF NOT EXISTS graph_version_items_au
AFTER UPDATE OF id, source, external_id, external_url, title, done, due_at, archived,
                parent_item_id, is_placeholder, is_task, project_id ON items BEGIN
  UPDATE graph_version SET n = n + 1;
END;

CREATE TRIGGER IF NOT EXISTS graph_version_dependencies_ai AFTER INSERT ON dependencies BEGIN
  UPDATE graph_version SET n = n + 1;
END;

CREATE TRIGGER IF NOT EXISTS graph_version_dependencies_ad AFTER DELETE ON dependencies BEGIN
  UPDATE graph_version SET n = n + 1;
END;
