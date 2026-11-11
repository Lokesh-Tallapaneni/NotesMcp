-- Migration 0016: files attached to items.
--
-- stored_name is the file's name inside the attachments directory (NULL for metadata that only
-- points at a provider's copy via upstream_url). mime_type is decided by the server, never taken
-- from the client.

CREATE TABLE IF NOT EXISTS attachments (
    id           TEXT PRIMARY KEY,
    item_id      TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'local',
    external_id  TEXT,
    file_name    TEXT NOT NULL,
    mime_type    TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL,
    upstream_url TEXT,
    stored_name  TEXT,
    added_by     TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attachments_item ON attachments(item_id, created_at);
