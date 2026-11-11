-- Migration 0013: a richer full-text index.
--
-- items_search replaces items_fts. Besides title and body it indexes what people actually search
-- by: external ids (1117, acme/web#501), tag names, the project name, and provider metadata
-- (state, work-item type, assignee). The porter tokenizer lets "running" find "run".
--
-- Columns: title, body, ids, tags, project, meta. The table keeps its own copy of the text and is
-- maintained by triggers on items, item_tags and projects. The backfill at the end indexes every
-- existing row once.

DROP TRIGGER IF EXISTS items_fts_ai;
DROP TRIGGER IF EXISTS items_fts_ad;
DROP TRIGGER IF EXISTS items_fts_au;
DROP TABLE IF EXISTS items_fts;

CREATE VIRTUAL TABLE IF NOT EXISTS items_search USING fts5(
  title, body, ids, tags, project, meta,
  tokenize = 'porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS items_search_ai AFTER INSERT ON items BEGIN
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

CREATE TRIGGER IF NOT EXISTS items_search_ad AFTER DELETE ON items BEGIN
  DELETE FROM items_search WHERE rowid = old.rowid;
END;

CREATE TRIGGER IF NOT EXISTS items_search_au
AFTER UPDATE OF title, body, source, external_id, project_id, raw_payload ON items BEGIN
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

-- Tag membership changes re-index the owning item.
CREATE TRIGGER IF NOT EXISTS items_search_tag_ai AFTER INSERT ON item_tags BEGIN
  DELETE FROM items_search WHERE rowid = (SELECT rowid FROM items WHERE id = new.item_id);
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
  FROM items i WHERE i.id = new.item_id;
END;

CREATE TRIGGER IF NOT EXISTS items_search_tag_ad AFTER DELETE ON item_tags BEGIN
  DELETE FROM items_search WHERE rowid = (SELECT rowid FROM items WHERE id = old.item_id);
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
  FROM items i WHERE i.id = old.item_id;
END;

-- Renaming a project re-indexes its items.
CREATE TRIGGER IF NOT EXISTS items_search_project_au AFTER UPDATE OF name ON projects BEGIN
  DELETE FROM items_search WHERE rowid IN (SELECT rowid FROM items WHERE project_id = new.id);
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
  FROM items i WHERE i.project_id = new.id;
END;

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
FROM items i;
