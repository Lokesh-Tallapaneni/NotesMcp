-- Every create replays its first answer for a repeated idempotency key (API-015). Creates whose
-- result is not one stored row (an attachment, a message, a saved view) keep the answer here;
-- item and project creates have none and re-read the row by target_id. A side table rather than
-- a new column, so the migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS).
CREATE TABLE IF NOT EXISTS idempotent_responses (
    kind     TEXT NOT NULL,
    key      TEXT NOT NULL,
    response TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);
