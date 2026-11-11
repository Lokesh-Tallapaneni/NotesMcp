-- Migration 0014: API key scopes/expiry and a per-item change log.
--
-- scope: read < write < admin. Keys minted before this migration keep full access ('admin').
-- expires_at: optional ISO timestamp after which the key stops authenticating.
-- item_changes: who changed which item, how, and under which request (for "Edited by" and audit).

ALTER TABLE api_keys ADD COLUMN scope TEXT NOT NULL DEFAULT 'admin';
ALTER TABLE api_keys ADD COLUMN expires_at TEXT;

CREATE TABLE IF NOT EXISTS item_changes (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id      TEXT NOT NULL,
  op           TEXT NOT NULL,
  actor_prefix TEXT NOT NULL,
  actor_label  TEXT NOT NULL,
  request_id   TEXT,
  at           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_item_changes_item ON item_changes(item_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_item_changes_at ON item_changes(at);
