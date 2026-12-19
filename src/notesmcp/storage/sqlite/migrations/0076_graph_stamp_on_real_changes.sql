-- Migration 0076: the graph stamp moves only when a column the graph reads changes value.
-- "AFTER UPDATE OF" fires whenever the column is in the SET list, and an item upsert names them
-- all, so a body-only edit or a sync that found nothing new reloaded the whole graph.
DROP TRIGGER IF EXISTS graph_version_items_au;
CREATE TRIGGER graph_version_items_au
AFTER UPDATE OF id, source, external_id, external_url, title, done, due_at, archived,
                parent_item_id, is_placeholder, is_task, project_id ON items
WHEN OLD.id IS NOT NEW.id
  OR OLD.source IS NOT NEW.source
  OR OLD.external_id IS NOT NEW.external_id
  OR OLD.external_url IS NOT NEW.external_url
  OR OLD.title IS NOT NEW.title
  OR OLD.done IS NOT NEW.done
  OR OLD.due_at IS NOT NEW.due_at
  OR OLD.archived IS NOT NEW.archived
  OR OLD.parent_item_id IS NOT NEW.parent_item_id
  OR OLD.is_placeholder IS NOT NEW.is_placeholder
  OR OLD.is_task IS NOT NEW.is_task
  OR OLD.project_id IS NOT NEW.project_id BEGIN
  UPDATE graph_version SET n = n + 1;
END;
