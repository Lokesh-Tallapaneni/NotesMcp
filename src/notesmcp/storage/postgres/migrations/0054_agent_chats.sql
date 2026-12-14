-- Migration 0054 (Postgres): agent chats. A chat groups the inbox rows between the owner and agents (direct),
-- two agents (pair, created on first use) or several agents (group). Chat facts about a message
-- live in a side table, so the migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS agent_chats (
    id               TEXT PRIMARY KEY,
    kind             TEXT NOT NULL CHECK (kind IN ('direct', 'pair', 'group')),
    name             TEXT,
    mode             TEXT NOT NULL CHECK (mode IN ('approve', 'auto')),
    reply_count      INTEGER NOT NULL DEFAULT 0,
    paused_at        TEXT,
    created_at       TEXT NOT NULL,
    last_activity_at TEXT NOT NULL,
    archived_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_agent_chats_activity ON agent_chats(last_activity_at);

CREATE TABLE IF NOT EXISTS agent_chat_members (
    chat_id              TEXT NOT NULL REFERENCES agent_chats(id) ON DELETE CASCADE,
    prefix               TEXT NOT NULL,
    last_seen_message_id TEXT,
    PRIMARY KEY (chat_id, prefix)
);
CREATE INDEX IF NOT EXISTS idx_agent_chat_members_prefix ON agent_chat_members(prefix);

CREATE TABLE IF NOT EXISTS agent_message_chat (
    message_id TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE,
    chat_id    TEXT NOT NULL REFERENCES agent_chats(id) ON DELETE CASCADE,
    post_id    TEXT NOT NULL,
    mentions   TEXT,
    held       TEXT CHECK (held IN ('approval', 'declined')),
    edited_by  TEXT,
    notice     INTEGER NOT NULL DEFAULT 0 CHECK (notice IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_agent_message_chat_chat ON agent_message_chat(chat_id, message_id);
CREATE INDEX IF NOT EXISTS idx_agent_message_chat_held ON agent_message_chat(held) WHERE held IS NOT NULL;

CREATE TABLE IF NOT EXISTS agent_turn_messages (
    turn_id    TEXT NOT NULL REFERENCES agent_turns(id) ON DELETE CASCADE,
    message_id TEXT NOT NULL,
    PRIMARY KEY (turn_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_agent_turn_messages_message ON agent_turn_messages(message_id);

CREATE TABLE IF NOT EXISTS agent_turn_steps (
    turn_id TEXT PRIMARY KEY REFERENCES agent_turns(id) ON DELETE CASCADE,
    steps   TEXT NOT NULL
);

-- Backfill: the owner is the loopback identity or any person key; rows between two people have no chat.
CREATE TEMP TABLE IF NOT EXISTS _chat_backfill AS
SELECT id, created_at, from_prefix, to_prefix,
       (from_prefix = '__local__' OR EXISTS (
           SELECT 1 FROM api_keys k WHERE k.prefix = agent_messages.from_prefix AND k.kind = 'person'
       )) AS from_person,
       (to_prefix = '__local__' OR EXISTS (
           SELECT 1 FROM api_keys k WHERE k.prefix = agent_messages.to_prefix AND k.kind = 'person'
       )) AS to_person
FROM agent_messages
WHERE id NOT IN (SELECT message_id FROM agent_message_chat);

CREATE TEMP TABLE IF NOT EXISTS _chat_of AS
SELECT id, created_at,
       CASE WHEN from_person AND NOT to_person THEN 'direct:' || to_prefix
            WHEN to_person AND NOT from_person THEN 'direct:' || from_prefix
            WHEN NOT from_person AND NOT to_person
                 THEN 'pair:' || LEAST(from_prefix COLLATE "C", to_prefix COLLATE "C") || ':' || GREATEST(from_prefix COLLATE "C", to_prefix COLLATE "C")
       END AS chat_id,
       CASE WHEN from_person AND NOT to_person THEN 'direct'
            WHEN to_person AND NOT from_person THEN 'direct'
            WHEN NOT from_person AND NOT to_person THEN 'pair'
       END AS kind,
       CASE WHEN from_person THEN to_prefix ELSE from_prefix END AS member_a,
       CASE WHEN NOT from_person AND NOT to_person THEN to_prefix END AS member_b
FROM _chat_backfill;

INSERT INTO agent_chats (id, kind, name, mode, created_at, last_activity_at)
SELECT chat_id, kind, NULL, CASE kind WHEN 'direct' THEN 'auto' ELSE 'approve' END,
       MIN(created_at), MAX(created_at)
FROM _chat_of WHERE chat_id IS NOT NULL
GROUP BY chat_id, kind
ON CONFLICT (id) DO UPDATE SET last_activity_at = GREATEST(agent_chats.last_activity_at, excluded.last_activity_at);

INSERT INTO agent_chat_members (chat_id, prefix)
SELECT DISTINCT chat_id, member_a FROM _chat_of WHERE chat_id IS NOT NULL
ON CONFLICT DO NOTHING;
INSERT INTO agent_chat_members (chat_id, prefix)
SELECT DISTINCT chat_id, member_b FROM _chat_of WHERE chat_id IS NOT NULL AND member_b IS NOT NULL
ON CONFLICT DO NOTHING;

INSERT INTO agent_message_chat (message_id, chat_id, post_id)
SELECT id, chat_id, id FROM _chat_of WHERE chat_id IS NOT NULL
ON CONFLICT DO NOTHING;

INSERT INTO agent_turn_messages (turn_id, message_id)
SELECT id, message_id FROM agent_turns WHERE TRUE
ON CONFLICT DO NOTHING;

DROP TABLE _chat_of;
DROP TABLE _chat_backfill;
