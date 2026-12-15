-- Migration 0061 (Postgres): how many times agents have answered each other to reach a chat message
-- (0 for the person's messages and for one that answers nothing). Past the limit the next answer
-- between agents waits for the owner. A side table, so the migration can run again; a row only
-- for a hop above 0.
CREATE TABLE IF NOT EXISTS agent_message_hops (
    message_id TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE,
    hop        INTEGER NOT NULL CHECK (hop > 0)
);
