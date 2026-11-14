-- Migration 0023: idempotency keys per operation kind, with a request fingerprint.
--
-- kind: which create the key belongs to ('item' or 'project'), so the same string used for both
--   never collides. Existing rows were all item creates.
-- target_id: the item or project the first call created.
-- request_hash: fingerprint of the normalised request; a repeat with a different one is refused.
--   NULL for rows written before this migration, which keep matching any repeat.
-- The primary key changes, so the table is rebuilt in one transaction. ALTER TABLE RENAME is
-- avoided: it re-checks every trigger in the schema and fails on databases with stale ones.

BEGIN;

CREATE TEMP TABLE idempotency_keys_old AS SELECT key, item_id, created_at FROM idempotency_keys;
DROP TABLE idempotency_keys;

CREATE TABLE idempotency_keys (
  kind         TEXT NOT NULL,
  key          TEXT NOT NULL,
  target_id    TEXT NOT NULL,
  request_hash TEXT,
  created_at   TEXT NOT NULL,
  PRIMARY KEY (kind, key)
);
CREATE INDEX IF NOT EXISTS idx_idempotency_keys_created ON idempotency_keys(created_at);

INSERT INTO idempotency_keys (kind, key, target_id, request_hash, created_at)
  SELECT 'item', key, item_id, NULL, created_at FROM idempotency_keys_old;
DROP TABLE idempotency_keys_old;

COMMIT;
