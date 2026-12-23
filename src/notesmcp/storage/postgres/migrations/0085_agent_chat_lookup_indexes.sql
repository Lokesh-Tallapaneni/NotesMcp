-- Migration 0085: post and reply lookups read an index instead of the whole table. A post is
-- found by agent_message_chat.post_id alone (get_post, a page of posts, a post's place in its
-- chat) and an answer's turn by agent_turns.reply_message_id; both tables grow with every
-- message, and neither column had an index.
CREATE INDEX IF NOT EXISTS idx_agent_message_chat_post ON agent_message_chat (post_id);
CREATE INDEX IF NOT EXISTS idx_agent_turns_reply
    ON agent_turns (reply_message_id) WHERE reply_message_id IS NOT NULL;
