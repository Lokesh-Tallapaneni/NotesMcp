-- Migration 0030: joins from tags (and other link tables) to items answer from an index.
--
-- Tag counts join item_tags to items to skip placeholders and archived rows. The primary key
-- index holds only the id, so each of the joined rows read the item row up to its flags, which
-- sit after the body. This index carries the flags next to the id.

CREATE INDEX IF NOT EXISTS idx_items_id_state ON items(id, is_placeholder, archived, source);
