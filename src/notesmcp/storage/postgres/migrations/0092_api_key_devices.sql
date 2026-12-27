-- Migration 0092 (Postgres): the name of the phone that uses a key ("Pixel 8"), sent by the app when it
-- connects, so Settings › Phone can tell phones apart. A side table, not a new column, so the
-- migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS).
CREATE TABLE IF NOT EXISTS api_key_devices (
    key_prefix TEXT PRIMARY KEY REFERENCES api_keys(prefix) ON DELETE CASCADE,
    name       TEXT NOT NULL
);
