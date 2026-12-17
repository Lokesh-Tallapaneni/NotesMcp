-- Migration 0071 (Postgres): agent groups and many conversations per agent or group. A group keeps
-- the members and the Approve each / Auto choice its conversations are made from; a conversation
-- is still one agent_chats row. Each agent keeps one session per conversation, so a new
-- conversation starts without the others' memory. Side tables and ON CONFLICT DO NOTHING keep
-- the migration safe to run again.
CREATE TABLE IF NOT EXISTS agent_groups (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    mode        TEXT NOT NULL CHECK (mode IN ('approve', 'auto')),
    created_at  TEXT NOT NULL,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_group_members (
    group_id TEXT NOT NULL REFERENCES agent_groups (id) ON DELETE CASCADE,
    prefix   TEXT NOT NULL,
    PRIMARY KEY (group_id, prefix)
);

CREATE TABLE IF NOT EXISTS agent_chat_groups (
    chat_id  TEXT PRIMARY KEY REFERENCES agent_chats (id) ON DELETE CASCADE,
    group_id TEXT NOT NULL REFERENCES agent_groups (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_agent_chat_groups_group ON agent_chat_groups (group_id);

CREATE TABLE IF NOT EXISTS agent_chat_sessions (
    agent_id     TEXT NOT NULL REFERENCES managed_agents (id) ON DELETE CASCADE,
    chat_id      TEXT NOT NULL REFERENCES agent_chats (id) ON DELETE CASCADE,
    session_ref  TEXT NOT NULL,
    -- 1 while session_ref is the session a remembering conversation copies on its first start.
    fork         INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, chat_id)
);

-- Each group chat becomes a group whose first conversation it is.
INSERT INTO agent_groups (id, name, mode, created_at, archived_at)
SELECT 'grp:' || substr(id, 7), COALESCE(name, 'Group'), mode, created_at, archived_at
FROM agent_chats WHERE kind = 'group'
ON CONFLICT (id) DO NOTHING;

INSERT INTO agent_group_members (group_id, prefix)
SELECT 'grp:' || substr(m.chat_id, 7), m.prefix
FROM agent_chat_members m JOIN agent_chats c ON c.id = m.chat_id
WHERE c.kind = 'group'
ON CONFLICT DO NOTHING;

INSERT INTO agent_chat_groups (chat_id, group_id)
SELECT id, 'grp:' || substr(id, 7) FROM agent_chats WHERE kind = 'group'
ON CONFLICT DO NOTHING;

-- The agent's one session so far carries on in its direct chat, now its first conversation.
INSERT INTO agent_chat_sessions (agent_id, chat_id, session_ref, last_used_at)
SELECT a.id, c.id, a.session_ref, a.updated_at
FROM managed_agents a JOIN agent_chats c ON c.id = 'direct:' || a.key_prefix
WHERE a.session_ref IS NOT NULL
ON CONFLICT DO NOTHING;
