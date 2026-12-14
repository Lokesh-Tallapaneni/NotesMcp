-- Migration 0015: what each logged change did, and whether a person has reviewed it.
--
-- diff: JSON {field: [old, new]} captured when the change was made (NULL for older rows and for
--       operations with nothing to revert, such as comments).
-- reviewed_at / review_state: set when someone accepts or reverts an agent's change from the Inbox.

ALTER TABLE item_changes ADD COLUMN diff TEXT;
ALTER TABLE item_changes ADD COLUMN reviewed_at TEXT;
ALTER TABLE item_changes ADD COLUMN review_state TEXT;
CREATE INDEX IF NOT EXISTS idx_item_changes_review ON item_changes(reviewed_at, id DESC);
