-- Migration 0002: copy rows from legacy per-backend tables into unified items.
-- Each block is run conditionally from Python (see _run_migration_0002 in unified.py);
-- missing or schema-drifted legacy tables are logged and skipped without aborting.
--
-- Real legacy schemas read from each adapter's cache/migrations/0001_initial.sql:
--   gh_items  : id, gh_number, title, body, state TEXT, closed_at, due_at,
--               snoozed_until, project_id, created_at, updated_at, archived, etag
--               — no gh_url, no is_task, no done column
--   td_items  : id, td_id, title, body, state TEXT, closed_at, due_at,
--               snoozed_until, project_id, priority, created_at, updated_at, archived
--               — done derived from state='closed'
--   az_items  : id, az_id, title, body, state TEXT, done INTEGER, closed_at,
--               due_at, snoozed_until, project_id, created_at, updated_at, archived
--               — has an explicit done column
--   nt_items  : id, nt_id, title, body, done INTEGER, done_at, due_at,
--               snoozed_until, project_id, created_at, updated_at, archived
--               — done INTEGER, no state column
--   blob_items: id, title, body, is_task, done, done_at, due_at, snoozed_until,
--               project_id, created_at, updated_at, archived
--               — blob adapter uses SQLite; block is kept
--
-- BLOCK:gh_items
INSERT OR IGNORE INTO items (
  id, source, external_id, external_url, title, body,
  is_task, done, created_at, updated_at, archived,
  assigned_to_me, raw_payload
)
SELECT
  id,
  'github',
  CAST(gh_number AS TEXT),
  NULL,
  title,
  body,
  1,
  CASE WHEN state = 'closed' THEN 1 ELSE 0 END,
  created_at,
  updated_at,
  archived,
  0,
  NULL
FROM gh_items;
-- END_BLOCK

-- BLOCK:td_items
INSERT OR IGNORE INTO items (
  id, source, external_id, external_url, title, body,
  is_task, done, created_at, updated_at, archived,
  assigned_to_me, raw_payload
)
SELECT
  id,
  'todoist',
  td_id,
  NULL,
  title,
  body,
  1,
  CASE WHEN state = 'closed' THEN 1 ELSE 0 END,
  created_at,
  updated_at,
  archived,
  0,
  NULL
FROM td_items;
-- END_BLOCK

-- BLOCK:az_items
INSERT OR IGNORE INTO items (
  id, source, external_id, external_url, title, body,
  is_task, done, created_at, updated_at, archived,
  assigned_to_me, raw_payload
)
SELECT
  id,
  'azure',
  CAST(az_id AS TEXT),
  NULL,
  title,
  body,
  1,
  done,
  created_at,
  updated_at,
  archived,
  0,
  NULL
FROM az_items;
-- END_BLOCK

-- BLOCK:nt_items
INSERT OR IGNORE INTO items (
  id, source, external_id, external_url, title, body,
  is_task, done, created_at, updated_at, archived,
  assigned_to_me, raw_payload
)
SELECT
  id,
  'notion',
  nt_id,
  NULL,
  title,
  body,
  1,
  done,
  created_at,
  updated_at,
  archived,
  0,
  NULL
FROM nt_items;
-- END_BLOCK

-- BLOCK:blob_items
INSERT OR IGNORE INTO items (
  id, source, external_id, external_url, title, body,
  is_task, done, created_at, updated_at, archived,
  assigned_to_me, raw_payload
)
SELECT
  id,
  'local',
  id,
  NULL,
  title,
  body,
  is_task,
  done,
  created_at,
  updated_at,
  archived,
  0,
  NULL
FROM blob_items;
-- END_BLOCK
