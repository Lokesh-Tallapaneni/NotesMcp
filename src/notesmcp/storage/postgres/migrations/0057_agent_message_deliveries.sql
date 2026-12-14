-- Migration 0057 (Postgres): when an agent first received a message (recv, drain or its own thread history), so the
-- person can no longer edit or take back what the agent already read. A side table, so the
-- migration can run again.
CREATE TABLE IF NOT EXISTS agent_message_deliveries (
    message_id   TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE,
    delivered_at TEXT NOT NULL
);
