-- Migration 0081: a trigram index on lower(title), so a title substring search (lower(title) LIKE)
-- reads only candidate rows, as SQLite's items_search_titles does. pg_trgm is a trusted
-- extension on Postgres 13+, but a host may not offer it: then the search still works and reads
-- every title, as before.
DO $$
BEGIN
  CREATE EXTENSION IF NOT EXISTS pg_trgm;
  CREATE INDEX IF NOT EXISTS items_search_title_trgm ON items USING gin (lower(title) gin_trgm_ops);
EXCEPTION WHEN OTHERS THEN
  RAISE NOTICE 'pg_trgm is not available (%): title substring search reads every title', SQLERRM;
END
$$;
