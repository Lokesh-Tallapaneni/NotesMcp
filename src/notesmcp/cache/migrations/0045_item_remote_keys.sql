-- A provider's stable id for an item, for providers whose external_id can change (SRCA-003).
--
-- GitHub keys items on owner/repo#number, which a repository rename or transfer changes; the
-- issue's node_id does not. A sync finds the item by this key first and files it under its new
-- external_id, so its local data (pin, priority, plan, dependencies, links, History) survives.
-- Rows from before this table get their key the first time their issue syncs.
CREATE TABLE IF NOT EXISTS item_remote_keys (
    source     TEXT NOT NULL,
    remote_key TEXT NOT NULL,
    item_id    TEXT NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE,
    PRIMARY KEY (source, remote_key)
);
