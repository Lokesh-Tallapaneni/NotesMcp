CREATE TABLE IF NOT EXISTS item_links (
  from_item_id TEXT NOT NULL,
  to_item_id   TEXT NOT NULL,
  link_type    TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  PRIMARY KEY (from_item_id, to_item_id, link_type),
  FOREIGN KEY (from_item_id) REFERENCES items(id) ON DELETE CASCADE,
  FOREIGN KEY (to_item_id)   REFERENCES items(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_item_links_from ON item_links(from_item_id);
CREATE INDEX IF NOT EXISTS idx_item_links_to   ON item_links(to_item_id);
