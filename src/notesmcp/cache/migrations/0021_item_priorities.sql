-- Migration 0021: a local-only priority per item (any source); absent row = no priority.

CREATE TABLE IF NOT EXISTS item_priorities (
    item_id TEXT PRIMARY KEY,
    level   TEXT NOT NULL CHECK (level IN ('urgent', 'high', 'medium', 'low')),
    set_at  TEXT NOT NULL
);
