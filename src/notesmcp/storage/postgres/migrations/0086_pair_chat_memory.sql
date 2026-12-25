-- Migration 0086 (Postgres): a chat with another agent keeps the memory of an agent that had only those.
-- 0071 and 0072 gave an agent's one session to its direct chat, else to a group chat; an agent
-- with only chats with other agents kept it for nothing. It now carries on in its most recently
-- active such chat (an open one before an archived one). One conversation per session.
INSERT INTO agent_chat_sessions (agent_id, chat_id, session_ref, last_used_at)
SELECT agent_id, chat_id, session_ref, updated_at
FROM (
    SELECT a.id AS agent_id, a.session_ref, a.updated_at,
           (SELECT c.id
            FROM agent_chats c JOIN agent_chat_members m ON m.chat_id = c.id
            WHERE m.prefix = a.key_prefix AND c.kind = 'pair'
            ORDER BY c.archived_at IS NOT NULL, c.last_activity_at DESC, c.id
            LIMIT 1) AS chat_id
    FROM managed_agents a
    WHERE a.session_ref IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM agent_chat_sessions s WHERE s.agent_id = a.id)
) picked
WHERE chat_id IS NOT NULL
ON CONFLICT DO NOTHING;
