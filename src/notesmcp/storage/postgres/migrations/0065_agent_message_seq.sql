-- Migration 0065 (Postgres): the last agent message sequence handed out, so a new message never
-- reuses one that retention deleted (a stored read mark would then hide it). Seeded above every
-- sequence and read mark so far; a database with none gets the row with its first message, so a
-- new database stays empty (db copy needs that). A side table, so the migration can run again.
CREATE TABLE IF NOT EXISTS agent_message_seq (
    id       INTEGER PRIMARY KEY CHECK (id = 1),
    last_seq BIGINT NOT NULL
);
INSERT INTO agent_message_seq (id, last_seq)
SELECT 1, top FROM (
    SELECT MAX(n) AS top FROM (
        SELECT COALESCE(MAX(seq), 0) AS n FROM agent_message_order
        UNION ALL SELECT COALESCE(MAX(seen_seq), 0) FROM agent_chat_seen
    ) AS marks
) AS highest WHERE top > 0
ON CONFLICT (id) DO NOTHING;
