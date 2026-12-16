-- Migration 0066 (Postgres): a record's change log (who changed which field from what to what,
-- and when), shown as History on the record's page. It goes with the record.
CREATE TABLE IF NOT EXISTS record_changes (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    record_id  TEXT NOT NULL REFERENCES records (id) ON DELETE CASCADE,
    op         TEXT NOT NULL,
    actor      TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    diff_json  TEXT,
    at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_record_changes_record ON record_changes (record_id, id);
