-- Migration 0056 (Postgres): drain_messages leases the messages it returns instead of acking them, so
-- a client that crashes before handling them gets them again once the lease runs out. A side
-- table, so the migration can run again.
CREATE TABLE IF NOT EXISTS agent_message_leases (
    message_id   TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE,
    leased_until TEXT NOT NULL
);
