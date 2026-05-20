CREATE TABLE nt_projects (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    parent_id   TEXT REFERENCES nt_projects(id) ON DELETE SET NULL,
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE nt_items (
    id            TEXT PRIMARY KEY,
    nt_id         TEXT NOT NULL UNIQUE,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL DEFAULT '',
    done          INTEGER NOT NULL DEFAULT 0,
    done_at       TEXT,
    due_at        TEXT,
    snoozed_until TEXT,
    project_id    TEXT REFERENCES nt_projects(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    archived      INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_nt_items_project  ON nt_items(project_id);
CREATE INDEX idx_nt_items_done     ON nt_items(done);
CREATE INDEX idx_nt_items_archived ON nt_items(archived);
CREATE INDEX idx_nt_items_snoozed  ON nt_items(snoozed_until);

CREATE VIRTUAL TABLE nt_items_fts USING fts5(
    title, body,
    content='nt_items', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER nt_items_ai AFTER INSERT ON nt_items BEGIN
    INSERT INTO nt_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER nt_items_au AFTER UPDATE ON nt_items BEGIN
    INSERT INTO nt_items_fts(nt_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
    INSERT INTO nt_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER nt_items_ad AFTER DELETE ON nt_items BEGIN
    INSERT INTO nt_items_fts(nt_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
END;

CREATE TABLE nt_tags (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE nt_item_tags (
    item_id TEXT NOT NULL REFERENCES nt_items(id) ON DELETE CASCADE,
    tag_id  TEXT NOT NULL REFERENCES nt_tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE nt_dependencies (
    blocker_id TEXT NOT NULL REFERENCES nt_items(id) ON DELETE CASCADE,
    blocked_id TEXT NOT NULL REFERENCES nt_items(id) ON DELETE CASCADE,
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id <> blocked_id)
);
CREATE INDEX idx_nt_deps_blocked ON nt_dependencies(blocked_id);
CREATE INDEX idx_nt_deps_blocker ON nt_dependencies(blocker_id);

CREATE TABLE nt_sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
