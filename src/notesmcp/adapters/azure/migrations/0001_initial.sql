CREATE TABLE az_projects (
    id          TEXT PRIMARY KEY,
    az_node_id  INTEGER NOT NULL UNIQUE,
    az_path     TEXT NOT NULL,
    name        TEXT NOT NULL,
    parent_id   TEXT REFERENCES az_projects(id) ON DELETE SET NULL,
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE az_items (
    id            TEXT PRIMARY KEY,
    az_id         INTEGER NOT NULL UNIQUE,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL,
    done          INTEGER NOT NULL DEFAULT 0,
    closed_at     TEXT,
    due_at        TEXT,
    snoozed_until TEXT,
    project_id    TEXT REFERENCES az_projects(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    archived      INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_az_items_project  ON az_items(project_id);
CREATE INDEX idx_az_items_done     ON az_items(done);
CREATE INDEX idx_az_items_archived ON az_items(archived);
CREATE INDEX idx_az_items_snoozed  ON az_items(snoozed_until);

CREATE VIRTUAL TABLE az_items_fts USING fts5(
    title, body,
    content='az_items', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER az_items_ai AFTER INSERT ON az_items BEGIN
    INSERT INTO az_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER az_items_au AFTER UPDATE ON az_items BEGIN
    INSERT INTO az_items_fts(az_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
    INSERT INTO az_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER az_items_ad AFTER DELETE ON az_items BEGIN
    INSERT INTO az_items_fts(az_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
END;

CREATE TABLE az_tags (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE az_item_tags (
    item_id TEXT NOT NULL REFERENCES az_items(id) ON DELETE CASCADE,
    tag_id  TEXT NOT NULL REFERENCES az_tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE az_dependencies (
    blocker_id TEXT NOT NULL REFERENCES az_items(id) ON DELETE CASCADE,
    blocked_id TEXT NOT NULL REFERENCES az_items(id) ON DELETE CASCADE,
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id <> blocked_id)
);
CREATE INDEX idx_az_deps_blocked ON az_dependencies(blocked_id);
CREATE INDEX idx_az_deps_blocker ON az_dependencies(blocker_id);

CREATE TABLE az_sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
