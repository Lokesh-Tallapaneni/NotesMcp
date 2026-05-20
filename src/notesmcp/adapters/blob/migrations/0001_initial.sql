-- Migration 0001: initial schema for blob adapter cache.
-- _schema_version is owned by the adapter and created before migrations run.

CREATE TABLE blob_projects (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    parent_id   TEXT REFERENCES blob_projects(id) ON DELETE SET NULL,
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE blob_items (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL DEFAULT '',
    is_task       INTEGER NOT NULL DEFAULT 0,
    done          INTEGER NOT NULL DEFAULT 0,
    done_at       TEXT,
    due_at        TEXT,
    snoozed_until TEXT,
    project_id    TEXT REFERENCES blob_projects(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    archived      INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_blob_items_project  ON blob_items(project_id);
CREATE INDEX idx_blob_items_done     ON blob_items(done);
CREATE INDEX idx_blob_items_archived ON blob_items(archived);
CREATE INDEX idx_blob_items_snoozed  ON blob_items(snoozed_until);

CREATE VIRTUAL TABLE blob_items_fts USING fts5(
    title, body,
    content='blob_items', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER blob_items_ai AFTER INSERT ON blob_items BEGIN
    INSERT INTO blob_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER blob_items_au AFTER UPDATE ON blob_items BEGIN
    INSERT INTO blob_items_fts(blob_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
    INSERT INTO blob_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER blob_items_ad AFTER DELETE ON blob_items BEGIN
    INSERT INTO blob_items_fts(blob_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
END;

CREATE TABLE blob_tags (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE blob_item_tags (
    item_id TEXT NOT NULL REFERENCES blob_items(id) ON DELETE CASCADE,
    tag_id  TEXT NOT NULL REFERENCES blob_tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE blob_dependencies (
    blocker_id TEXT NOT NULL REFERENCES blob_items(id) ON DELETE CASCADE,
    blocked_id TEXT NOT NULL REFERENCES blob_items(id) ON DELETE CASCADE,
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id <> blocked_id)
);
CREATE INDEX idx_blob_deps_blocked ON blob_dependencies(blocked_id);
CREATE INDEX idx_blob_deps_blocker ON blob_dependencies(blocker_id);

CREATE TABLE blob_sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
