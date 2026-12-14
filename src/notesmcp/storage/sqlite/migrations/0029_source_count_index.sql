-- Migration 0029: per-source counts answer from an index.
--
-- Every source card (and so every sidebar refresh) counts the source's live items. The existing
-- source indexes do not hold is_placeholder, so each count read every row of the source, bodies
-- included. This index covers the per-source totals, open and assigned-to-me counts.

CREATE INDEX IF NOT EXISTS idx_items_source_state
  ON items(source, archived, is_placeholder, assigned_to_me, done, is_task);
