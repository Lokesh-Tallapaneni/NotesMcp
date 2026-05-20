CREATE TABLE td_projects (
    id          TEXT PRIMARY KEY,
    td_id       TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    parent_id   TEXT REFERENCES td_projects(id) ON DELETE SET NULL,
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE td_items (
    id            TEXT PRIMARY KEY,
    td_id         TEXT NOT NULL UNIQUE,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL,
    closed_at     TEXT,
    due_at        TEXT,
    snoozed_until TEXT,
    project_id    TEXT REFERENCES td_projects(id) ON DELETE SET NULL,
    priority      INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    archived      INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_td_items_project  ON td_items(project_id);
CREATE INDEX idx_td_items_state    ON td_items(state);
CREATE INDEX idx_td_items_archived ON td_items(archived);
CREATE INDEX idx_td_items_snoozed  ON td_items(snoozed_until);

CREATE VIRTUAL TABLE td_items_fts USING fts5(
    title, body,
    content='td_items', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER td_items_ai AFTER INSERT ON td_items BEGIN
    INSERT INTO td_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER td_items_au AFTER UPDATE ON td_items BEGIN
    INSERT INTO td_items_fts(td_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
    INSERT INTO td_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER td_items_ad AFTER DELETE ON td_items BEGIN
    INSERT INTO td_items_fts(td_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
END;

CREATE TABLE td_tags (
    id     TEXT PRIMARY KEY,
    td_id  TEXT UNIQUE,
    name   TEXT NOT NULL UNIQUE
);

CREATE TABLE td_item_tags (
    item_id TEXT NOT NULL REFERENCES td_items(id) ON DELETE CASCADE,
    tag_id  TEXT NOT NULL REFERENCES td_tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE td_dependencies (
    blocker_id TEXT NOT NULL REFERENCES td_items(id) ON DELETE CASCADE,
    blocked_id TEXT NOT NULL REFERENCES td_items(id) ON DELETE CASCADE,
    source     TEXT NOT NULL DEFAULT 'user',
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id <> blocked_id)
);
CREATE INDEX idx_td_deps_blocked ON td_dependencies(blocked_id);
CREATE INDEX idx_td_deps_blocker ON td_dependencies(blocker_id);

CREATE TABLE td_sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
