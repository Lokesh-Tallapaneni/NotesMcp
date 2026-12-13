-- Migration 0055 (Postgres): the agent-to-agent reply limit lives on the chat (reply_count, paused_at).
-- Carry each pair's count and pause into its pair chat, then drop the old table; the table is
-- recreated empty first so the migration can run again.
CREATE TABLE IF NOT EXISTS agent_pair_state (
    pair       TEXT PRIMARY KEY,
    replies    INTEGER NOT NULL DEFAULT 0,
    paused_at  TEXT
);

UPDATE agent_chats SET
    reply_count = COALESCE((SELECT s.replies FROM agent_pair_state s
                            WHERE 'pair:' || REPLACE(s.pair, '|', ':') = agent_chats.id),
                           reply_count),
    paused_at = COALESCE((SELECT s.paused_at FROM agent_pair_state s
                          WHERE 'pair:' || REPLACE(s.pair, '|', ':') = agent_chats.id),
                         paused_at)
WHERE kind = 'pair';

DROP TABLE IF EXISTS agent_pair_state;
