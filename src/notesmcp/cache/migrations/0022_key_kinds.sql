-- Migration 0022: who holds each API key, and whether each logged change was made by an agent.
--
-- api_keys.kind: 'agent' (an AI tool; its changes wait for review) or 'person' (an app the owner
--   uses, such as a phone; treated like the dashboard). Existing keys stay agents.
-- item_changes.by_agent: 1 when an agent made the change. Older rows keep the previous rule:
--   any actor other than the dashboard ('local') or the server ('system') was an agent.

ALTER TABLE api_keys ADD COLUMN kind TEXT NOT NULL DEFAULT 'agent' CHECK (kind IN ('agent', 'person'));
ALTER TABLE item_changes ADD COLUMN by_agent INTEGER NOT NULL DEFAULT 0;
UPDATE item_changes SET by_agent = 1 WHERE actor_prefix NOT IN ('local', 'system');
