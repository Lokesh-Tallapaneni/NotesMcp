-- Migration 0050: comments kept by this server, on local items and on records.
-- A synced item's comments stay at its provider. A deleted comment keeps its row (deleted_at)
-- so Undo can bring it back; the people a comment mentions are indexed beside it, apart from
-- item_mentions, so a body edit that rewrites the body's mentions never drops a comment's.

CREATE TABLE IF NOT EXISTS comments (
    id            TEXT PRIMARY KEY,
    target_kind   TEXT NOT NULL CHECK (target_kind IN ('item', 'record')),
    target_id     TEXT NOT NULL,
    author_prefix TEXT NOT NULL,
    author_label  TEXT NOT NULL,
    author_kind   TEXT NOT NULL,
    body          TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    edited        INTEGER NOT NULL DEFAULT 0,
    deleted_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_comments_target ON comments(target_kind, target_id, created_at);

CREATE TABLE IF NOT EXISTS comment_mentions (
    comment_id  TEXT NOT NULL,
    target_kind TEXT NOT NULL,
    target_id   TEXT NOT NULL,
    person_id   TEXT NOT NULL,
    PRIMARY KEY (comment_id, person_id)
);
CREATE INDEX IF NOT EXISTS idx_comment_mentions_target ON comment_mentions(target_kind, target_id);
CREATE INDEX IF NOT EXISTS idx_comment_mentions_person ON comment_mentions(person_id);

-- Deleting an item or a record for good takes its comments with it, whichever path deletes it.
CREATE TRIGGER IF NOT EXISTS comments_items_ad AFTER DELETE ON items BEGIN
  DELETE FROM comment_mentions WHERE target_kind = 'item' AND target_id = OLD.id;
  DELETE FROM comments WHERE target_kind = 'item' AND target_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS comments_records_ad AFTER DELETE ON records BEGIN
  DELETE FROM comment_mentions WHERE target_kind = 'record' AND target_id = OLD.id;
  DELETE FROM comments WHERE target_kind = 'record' AND target_id = OLD.id;
END;
