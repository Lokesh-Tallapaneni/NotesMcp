-- The SQL functions the cache calls by their SQLite names, with SQLite's answers (PG 16+).
-- Installed by the driver on open; CREATE OR REPLACE keeps it safe to run every time.
-- A one-expression SQL function is inlined into the query unless STRICT stops it: those whose
-- body already gives NULL for NULL are not declared STRICT.

-- SQLite's NOCASE: equal and sorted ignoring case (Unicode, where SQLite folds ASCII only).
CREATE COLLATION IF NOT EXISTS nocase
  (provider = icu, locale = 'und-u-ks-level2', deterministic = false);

-- A value without an offset is UTC, as in SQLite, so the answer never depends on the session's
-- zone; that makes it IMMUTABLE, and julianday(due_at) and julianday(snoozed_until) indexable.
-- Text that only looks like a date (31 February) is no date, not an error that would refuse
-- the whole row: pg_input_is_valid (PG 16+) checks before the cast.
-- It is in indexes (migration 0080): a change to its answers ships a migration that rebuilds
-- them, as 0084 does; tests/storage/test_indexed_functions.py holds every change to that.
CREATE OR REPLACE FUNCTION julianday(value text) RETURNS double precision
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN value !~ '^\d{4}-\d{2}-\d{2}' THEN NULL
    WHEN value ~ '\d{2}:\d{2}(:\d{2}(\.\d*)?)?\s*([Zz]|[+-]\d{2}(:?\d{2})?)$' THEN
      CASE WHEN pg_input_is_valid(value, 'timestamptz')
        THEN EXTRACT(EPOCH FROM value::timestamptz)::double precision / 86400.0 + 2440587.5 END
    WHEN pg_input_is_valid(value, 'timestamp')
      THEN EXTRACT(EPOCH FROM value::timestamp)::double precision / 86400.0 + 2440587.5
  END
$$;

-- A string comes back unquoted, true and false as 1 and 0, anything else as JSON text.
CREATE OR REPLACE FUNCTION json_extract(doc jsonb, path text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT CASE jsonb_typeof(v) WHEN 'boolean' THEN CASE WHEN v = 'true'::jsonb THEN '1' ELSE '0' END
    ELSE v #>> '{}' END
  FROM (SELECT jsonb_path_query_first(doc, path::jsonpath) AS v) AS found
$$;

CREATE OR REPLACE FUNCTION json_extract(doc text, path text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT json_extract(doc::jsonb, path)
$$;

-- SQLite's json_type names: null, true, false, integer, real, text, array, object (NULL when
-- the path is missing).
CREATE OR REPLACE FUNCTION json_type(doc text, path text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT CASE jsonb_typeof(v)
    WHEN 'string' THEN 'text'
    WHEN 'number' THEN CASE WHEN v::text ~ '^-?\d+$' THEN 'integer' ELSE 'real' END
    WHEN 'boolean' THEN v::text
    ELSE jsonb_typeof(v) END
  FROM (SELECT jsonb_path_query_first(doc::jsonb, path::jsonpath) AS v) AS found
$$;

CREATE OR REPLACE FUNCTION json_valid(doc text) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT doc IS JSON
$$;

CREATE OR REPLACE FUNCTION instr(haystack text, needle text) RETURNS integer
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT strpos(haystack, needle)
$$;

CREATE OR REPLACE FUNCTION ulower(value text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT lower(value)
$$;

CREATE OR REPLACE FUNCTION notesmcp_to_char_pattern(fmt text) RETURNS text
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE AS $$
BEGIN
  RETURN CASE fmt
    WHEN '%Y-%m-%d' THEN 'YYYY-MM-DD'
    WHEN '%Y-%m-%d %H' THEN 'YYYY-MM-DD HH24'
    WHEN '%Y-%m' THEN 'YYYY-MM'
    WHEN '%G-W%V' THEN 'IYYY-"W"IW'
    ELSE notesmcp_unsupported_format(fmt)
  END;
END
$$;

CREATE OR REPLACE FUNCTION notesmcp_unsupported_format(fmt text) RETURNS text
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE AS $$
BEGIN
  RAISE EXCEPTION 'local_strftime has no Postgres pattern for %', fmt
    USING ERRCODE = 'invalid_parameter_value';
END
$$;

CREATE OR REPLACE FUNCTION local_strftime(value text, fmt text, zone text) RETURNS text
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  -- Text that only looks like a date (31 February) is no date, as julianday reads it.
  SELECT CASE WHEN value ~ '^\d{4}-\d{2}-\d{2}' AND pg_input_is_valid(value, 'timestamptz')
    THEN to_char(value::timestamptz AT TIME ZONE zone, notesmcp_to_char_pattern(fmt)) END
$$;

CREATE OR REPLACE FUNCTION notesmcp_group_concat_step(acc text, value text, sep text)
RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN value IS NULL THEN acc WHEN acc IS NULL THEN value ELSE acc || sep || value END
$$;

CREATE OR REPLACE AGGREGATE group_concat(text, text) (
  SFUNC = notesmcp_group_concat_step,
  STYPE = text
);

-- SQLite's json_each: one row per member of an object (key = name) or array (key = index),
-- value as SQLite gives it (a string unquoted, anything else as JSON text) and its type name.
CREATE OR REPLACE FUNCTION json_each(doc text) RETURNS TABLE (key text, value text, type text)
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  WITH members AS (
    SELECT o.key, o.value FROM jsonb_each(
      CASE WHEN jsonb_typeof(doc::jsonb) = 'object' THEN doc::jsonb END) AS o
    UNION ALL
    SELECT (a.ordinality - 1)::text, a.value FROM jsonb_array_elements(
      CASE WHEN jsonb_typeof(doc::jsonb) = 'array' THEN doc::jsonb END) WITH ORDINALITY AS a
  )
  SELECT key,
    CASE jsonb_typeof(value) WHEN 'string' THEN value #>> '{}' WHEN 'null' THEN NULL
      ELSE value::text END,
    CASE jsonb_typeof(value)
      WHEN 'string' THEN 'text'
      WHEN 'number' THEN CASE WHEN value::text ~ '^-?\d+$' THEN 'integer' ELSE 'real' END
      WHEN 'boolean' THEN value::text
      ELSE jsonb_typeof(value) END
  FROM members
$$;

-- One search word as a prefix, matched stemmed (english) or as typed (simple); english alone
-- drops a common word such as "the" or "or", and the query would then no longer require it.
-- One lexeme when both give the same ("pay"), so ranking does not count it twice.
CREATE OR REPLACE FUNCTION notesmcp_search_term(word text) RETURNS tsquery
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT CASE WHEN stemmed::text = typed::text THEN typed ELSE stemmed || typed END
  FROM (SELECT to_tsquery('english', word || ':*') AS stemmed,
               to_tsquery('simple', word || ':*') AS typed) AS forms
$$;

-- SQLite's snippet() on Postgres: a window of the body when the body matches, else of the title,
-- hits in chr(2)/chr(3) and '…' where the window cuts the text. The body counts as matching on
-- the words the index reads (split as items_search_words splits, which runs only after this file
-- on a new database), so a word found only in a link or an email does not fall back to the title.
-- Link targets are dropped first: the snippet shows a link by its label.
CREATE OR REPLACE FUNCTION notesmcp_snippet(body text, title text, q tsquery) RETURNS text
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN at = 0 THEN frag
    ELSE CASE WHEN at > 1 THEN '…' ELSE '' END || frag
      || CASE WHEN at + length(bare) <= length(src) THEN '…' ELSE '' END
  END
  FROM (
    SELECT src, frag, bare, position(bare IN src) AS at
    FROM (
      SELECT src, frag, replace(replace(frag, chr(2), ''), chr(3), '') AS bare
      FROM (
        SELECT src, ts_headline('english', src, q,
          'StartSel=' || chr(2) || ', StopSel=' || chr(3)
          || ', MaxFragments=1, MaxWords=12, MinWords=3') AS frag
        FROM (
          SELECT CASE
            WHEN (to_tsvector('english', words) || to_tsvector('simple', words)) @@ q
              THEN regexp_replace(body, '\]\([^)]*\)', ']', 'g')
            ELSE COALESCE(title, '')
          END AS src
          FROM (SELECT regexp_replace(COALESCE(body, ''), '[^[:alnum:]]+', ' ', 'g') AS words) AS w
        ) AS chosen
      ) AS lit
    ) AS plain
  ) AS placed
$$;
