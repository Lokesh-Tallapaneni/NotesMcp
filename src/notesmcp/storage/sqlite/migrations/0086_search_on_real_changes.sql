-- Migration 0086: the search triggers re-index an item only when a column they hold really
-- changed. A sync that only completes, snoozes or re-dates an item still names title, body and
-- raw_payload in its upsert, and each such write rebuilt the whole search document (porter
-- tokens, tags, project, meta) and its title trigrams. 0076 fixed the same for the graph stamp.
DROP TRIGGER IF EXISTS items_search_au;
CREATE TRIGGER items_search_au
AFTER UPDATE OF title, body, source, external_id, project_id, raw_payload ON items
WHEN old.title IS NOT new.title OR old.body IS NOT new.body OR old.source IS NOT new.source
  OR old.external_id IS NOT new.external_id OR old.project_id IS NOT new.project_id
  OR old.raw_payload IS NOT new.raw_payload
BEGIN
  DELETE FROM items_search WHERE rowid = old.rowid;
  INSERT INTO items_search(rowid, title, body, ids, tags, project, meta)
  SELECT i.rowid, i.title, i.body,
    CASE WHEN i.source = 'local' THEN '' ELSE COALESCE(i.external_id, '') END || ' ' || i.source,
    COALESCE((SELECT group_concat(t.name, ' ') FROM item_tags it JOIN tags t ON t.id = it.tag_id
              WHERE it.item_id = i.id), ''),
    COALESCE((SELECT p.name FROM projects p WHERE p.id = i.project_id), ''),
    CASE WHEN json_valid(i.raw_payload) THEN
      COALESCE(json_extract(i.raw_payload, '$.state'), '') || ' ' ||
      COALESCE(json_extract(i.raw_payload, '$.work_item_type'), '') || ' ' ||
      COALESCE(json_extract(i.raw_payload, '$.assignee.displayName'), '') || ' ' ||
      COALESCE(json_extract(i.raw_payload, '$.assignee.uniqueName'), '')
    ELSE '' END
  FROM items i WHERE i.rowid = new.rowid;
END;

DROP TRIGGER IF EXISTS items_search_titles_au;
CREATE TRIGGER items_search_titles_au AFTER UPDATE OF title ON items
WHEN old.title IS NOT new.title
BEGIN
  INSERT INTO items_search_titles(items_search_titles, rowid, title)
  VALUES ('delete', old.rowid, old.title);
  INSERT INTO items_search_titles(rowid, title) VALUES (new.rowid, new.title);
END;
