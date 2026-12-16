-- Migration 0058 (Postgres): how far the person has read each chat with agents, so a chat with a new
-- message for them shows as unread. Kept apart from acks, which belong to whichever inbox reads
-- the message. A side table, so the migration can run again; chats that exist already count as
-- read, so an upgrade does not light every row up.
CREATE TABLE IF NOT EXISTS agent_chat_seen (
    chat_id  TEXT PRIMARY KEY REFERENCES agent_chats(id) ON DELETE CASCADE,
    seen_seq BIGINT NOT NULL
);
INSERT INTO agent_chat_seen (chat_id, seen_seq)
SELECT c.chat_id, MAX(o.seq)
FROM agent_message_chat c JOIN agent_message_order o ON o.message_id = c.message_id
GROUP BY c.chat_id
ON CONFLICT (chat_id) DO NOTHING;
