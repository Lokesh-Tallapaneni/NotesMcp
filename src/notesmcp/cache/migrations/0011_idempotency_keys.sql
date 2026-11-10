-- Migration 0011: idempotency keys for create calls.
--
-- A retried tool call that carries the same key returns the item the first call created instead
-- of creating a duplicate. Rows are pruned after a day on every insert.

CREATE TABLE IF NOT EXISTS idempotency_keys (
  key        TEXT PRIMARY KEY,
  item_id    TEXT NOT NULL,
  created_at TEXT NOT NULL
);
