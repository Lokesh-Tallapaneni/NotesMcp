-- Migration 0017: items pinned to the top of the Notes list.

CREATE TABLE IF NOT EXISTS pinned_items (
    item_id   TEXT PRIMARY KEY,
    pinned_at TEXT NOT NULL
);
