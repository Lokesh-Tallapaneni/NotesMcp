-- Migration 0082: each record's top-level text values in one string, so a record search skips
-- records that cannot match before parsing their JSON field by field. A side table, so the
-- migration can run again (SQLite has no ADD COLUMN IF NOT EXISTS); kept by triggers, so every
-- write path stays in step, and never copied (db copy: the target's triggers fill it).
CREATE TABLE IF NOT EXISTS record_search_text (
    record_id TEXT PRIMARY KEY REFERENCES records (id) ON DELETE CASCADE,
    text      TEXT NOT NULL
);

INSERT INTO record_search_text (record_id, text)
SELECT r.id, COALESCE(
  (SELECT group_concat(value, char(10)) FROM json_each(r.data_json) WHERE type = 'text'), '')
FROM records r WHERE true
ON CONFLICT (record_id) DO UPDATE SET text = excluded.text;

CREATE TRIGGER IF NOT EXISTS record_search_text_ai AFTER INSERT ON records BEGIN
  INSERT INTO record_search_text (record_id, text)
  VALUES (new.id, COALESCE(
    (SELECT group_concat(value, char(10)) FROM json_each(new.data_json) WHERE type = 'text'), ''))
  ON CONFLICT (record_id) DO UPDATE SET text = excluded.text;
END;

CREATE TRIGGER IF NOT EXISTS record_search_text_au AFTER UPDATE OF data_json ON records BEGIN
  INSERT INTO record_search_text (record_id, text)
  VALUES (new.id, COALESCE(
    (SELECT group_concat(value, char(10)) FROM json_each(new.data_json) WHERE type = 'text'), ''))
  ON CONFLICT (record_id) DO UPDATE SET text = excluded.text;
END;
