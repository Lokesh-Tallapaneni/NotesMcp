-- Migration 0076: the graph stamp moves only when a column the graph reads changes value.
-- "AFTER UPDATE OF" fires whenever the column is in the SET list, and an item upsert names them
-- all, so a body-only edit or a sync that found nothing new reloaded the whole graph.
DROP TRIGGER IF EXISTS graph_version_items_au ON items;
CREATE TRIGGER graph_version_items_au
  AFTER UPDATE OF id, source, external_id, external_url, title, done, due_at, archived,
                  parent_item_id, is_placeholder, is_task, project_id ON items
  FOR EACH ROW
  WHEN (OLD.id IS DISTINCT FROM NEW.id
    OR OLD.source IS DISTINCT FROM NEW.source
    OR OLD.external_id IS DISTINCT FROM NEW.external_id
    OR OLD.external_url IS DISTINCT FROM NEW.external_url
    OR OLD.title IS DISTINCT FROM NEW.title
    OR OLD.done IS DISTINCT FROM NEW.done
    OR OLD.due_at IS DISTINCT FROM NEW.due_at
    OR OLD.archived IS DISTINCT FROM NEW.archived
    OR OLD.parent_item_id IS DISTINCT FROM NEW.parent_item_id
    OR OLD.is_placeholder IS DISTINCT FROM NEW.is_placeholder
    OR OLD.is_task IS DISTINCT FROM NEW.is_task
    OR OLD.project_id IS DISTINCT FROM NEW.project_id)
  EXECUTE FUNCTION graph_version_bump();
