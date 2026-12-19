-- Migration 0082: each record's top-level text values in one string, so a record search skips
-- records that cannot match before parsing their JSON field by field (as on SQLite). Kept by a
-- trigger, never copied (db copy: the target's trigger fills it).
CREATE TABLE IF NOT EXISTS record_search_text (
    record_id TEXT PRIMARY KEY REFERENCES records (id) ON DELETE CASCADE,
    text      TEXT NOT NULL
);

INSERT INTO record_search_text (record_id, text)
SELECT r.id, COALESCE(
  (SELECT string_agg(value, E'\n') FROM json_each(r.data_json) WHERE type = 'text'), '')
FROM records r
ON CONFLICT (record_id) DO UPDATE SET text = excluded.text;

CREATE OR REPLACE FUNCTION record_search_text_keep() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO record_search_text (record_id, text)
  VALUES (NEW.id, COALESCE(
    (SELECT string_agg(value, E'\n') FROM json_each(NEW.data_json) WHERE type = 'text'), ''))
  ON CONFLICT (record_id) DO UPDATE SET text = excluded.text;
  RETURN NULL;
END
$$;

DROP TRIGGER IF EXISTS record_search_text_keep ON records;
CREATE TRIGGER record_search_text_keep AFTER INSERT OR UPDATE OF data_json ON records
  FOR EACH ROW EXECUTE FUNCTION record_search_text_keep();
