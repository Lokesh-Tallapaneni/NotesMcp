-- Migration 0086: the search trigger re-indexes an item only when a column it holds really
-- changed (as on SQLite). A sync that only completes, snoozes or re-dates an item still names
-- title, body and raw_payload in its upsert, and each such write rebuilt the search document.
DROP TRIGGER IF EXISTS items_search_au ON items;
CREATE TRIGGER items_search_au
  AFTER UPDATE OF title, body, source, external_id, project_id, raw_payload ON items
  FOR EACH ROW
  WHEN (OLD.title IS DISTINCT FROM NEW.title OR OLD.body IS DISTINCT FROM NEW.body
    OR OLD.source IS DISTINCT FROM NEW.source OR OLD.external_id IS DISTINCT FROM NEW.external_id
    OR OLD.project_id IS DISTINCT FROM NEW.project_id
    OR OLD.raw_payload IS DISTINCT FROM NEW.raw_payload)
  EXECUTE FUNCTION items_search_item_changed();
