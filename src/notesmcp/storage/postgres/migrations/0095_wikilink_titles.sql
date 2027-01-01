-- Migration 0095 (Postgres): the titles each body names as [[Title]], so a link waits for an item that
-- does not exist yet, and the titles an item had before, so a link to an old title still opens it.
-- to_item_id is the item a link is connected to: it stays there when another item takes the title.
-- title_key is the title without case or extra spaces. Existing bodies are indexed once, in
-- cache/unified.py.
CREATE TABLE IF NOT EXISTS item_wikilinks (
    from_item_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    title_key    TEXT NOT NULL,
    title        TEXT NOT NULL,
    to_item_id   TEXT REFERENCES items (id) ON DELETE SET NULL,
    PRIMARY KEY (from_item_id, title_key)
);
CREATE INDEX IF NOT EXISTS idx_item_wikilinks_title ON item_wikilinks (title_key);
CREATE INDEX IF NOT EXISTS idx_item_wikilinks_to ON item_wikilinks (to_item_id);
CREATE TABLE IF NOT EXISTS item_title_aliases (
    title_key TEXT NOT NULL,
    item_id   TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    title     TEXT NOT NULL,
    PRIMARY KEY (title_key, item_id)
);
CREATE INDEX IF NOT EXISTS idx_item_title_aliases_item ON item_title_aliases (item_id);
