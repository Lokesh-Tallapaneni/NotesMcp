-- 0008_agent_messaging.sql
-- Adds the agent-to-agent messaging surface: a directory of registered agents
-- and an immutable per-pair conversation log. Identity = API-key prefix
-- (already authenticated by the API-key middleware); display_name is purely
-- cosmetic. Message IDs are ULIDs so `WHERE id > $cursor ORDER BY id` is
-- monotonic and we don't need a separate sequence column.

CREATE TABLE IF NOT EXISTS agents (
  prefix          TEXT PRIMARY KEY,
  display_name    TEXT NOT NULL,
  registered_at   TEXT NOT NULL,
  last_seen_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_messages (
  id              TEXT PRIMARY KEY,
  from_prefix     TEXT NOT NULL,
  to_prefix       TEXT NOT NULL,
  reply_to        TEXT,
  body            TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  acked_at        TEXT
);

CREATE INDEX IF NOT EXISTS idx_agent_messages_inbox
  ON agent_messages (to_prefix, id);
CREATE INDEX IF NOT EXISTS idx_agent_messages_thread
  ON agent_messages (to_prefix, from_prefix, id);
CREATE INDEX IF NOT EXISTS idx_agent_messages_unacked
  ON agent_messages (to_prefix, acked_at) WHERE acked_at IS NULL;
