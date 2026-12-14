-- Migration 0024: webhook delivery ids, so a replay is recognised after a restart.
--
-- One row per delivery a source accepted (signature checked). Rows older than the replay window
-- are pruned on every insert, like idempotency keys.

CREATE TABLE IF NOT EXISTS webhook_deliveries (
  source      TEXT NOT NULL,
  delivery_id TEXT NOT NULL,
  seen_at     TEXT NOT NULL,
  PRIMARY KEY (source, delivery_id)
);
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_seen ON webhook_deliveries(seen_at);
