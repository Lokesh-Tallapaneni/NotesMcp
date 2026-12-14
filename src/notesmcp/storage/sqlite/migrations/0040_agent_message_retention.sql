-- Read agent messages are dropped after a retention period when a new one is sent (CACHE-013);
-- this index keeps that delete from scanning the whole table.
CREATE INDEX IF NOT EXISTS idx_agent_messages_acked_age
  ON agent_messages (created_at) WHERE acked_at IS NOT NULL;
