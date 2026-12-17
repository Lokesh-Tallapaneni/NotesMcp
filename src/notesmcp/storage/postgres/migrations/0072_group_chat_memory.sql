-- Migration 0072 (Postgres): a group chat keeps the memory of an agent that had no direct chat.
-- An agent with no direct chat kept its one session for nothing after 0071: the session now
-- carries on in its most recently active group chat (an open one before an archived one), so
-- that conversation keeps its memory. One conversation per session, so no two share one.
INSERT INTO agent_chat_sessions (agent_id, chat_id, session_ref, last_used_at)
SELECT agent_id, chat_id, session_ref, updated_at
FROM (
    SELECT a.id AS agent_id, a.session_ref, a.updated_at,
           (SELECT c.id
            FROM agent_chats c JOIN agent_chat_members m ON m.chat_id = c.id
            WHERE m.prefix = a.key_prefix AND c.kind = 'group'
            ORDER BY c.archived_at IS NOT NULL, c.last_activity_at DESC, c.id
            LIMIT 1) AS chat_id
    FROM managed_agents a
    WHERE a.session_ref IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM agent_chat_sessions s WHERE s.agent_id = a.id)
) picked
WHERE chat_id IS NOT NULL
ON CONFLICT DO NOTHING;
