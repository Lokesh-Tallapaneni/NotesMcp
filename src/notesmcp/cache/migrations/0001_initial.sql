PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS items (
  id              TEXT PRIMARY KEY,
  source          TEXT NOT NULL,
  external_id     TEXT,
  external_url    TEXT,
  title           TEXT NOT NULL,
  body            TEXT NOT NULL DEFAULT '',
  is_task         INTEGER NOT NULL DEFAULT 0,
  done            INTEGER NOT NULL DEFAULT 0,
  done_at         TEXT,
  due_at          TEXT,
  snoozed_until   TEXT,
  project_id      TEXT,
  assigned_to_me  INTEGER NOT NULL DEFAULT 0,
  archived        INTEGER NOT NULL DEFAULT 0,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  raw_payload     TEXT,
  UNIQUE(source, external_id)
);

CREATE INDEX IF NOT EXISTS items_source_assigned_open
  ON items(source, assigned_to_me, done, archived);
CREATE INDEX IF NOT EXISTS items_updated_at_desc
  ON items(updated_at DESC);

CREATE TABLE IF NOT EXISTS projects (
  id            TEXT PRIMARY KEY,
  source        TEXT NOT NULL DEFAULT 'local',
  external_id   TEXT,
  parent_id     TEXT,
  name          TEXT NOT NULL,
  archived      INTEGER NOT NULL DEFAULT 0,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL,
  UNIQUE(source, external_id)
);

CREATE TABLE IF NOT EXISTS tags (
  id    TEXT PRIMARY KEY,
  name  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS item_tags (
  item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  tag_id  TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE IF NOT EXISTS dependencies (
  blocker_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  blocked_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  PRIMARY KEY (blocker_id, blocked_id)
);
