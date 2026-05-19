CREATE TABLE gh_projects (
    id              TEXT PRIMARY KEY,
    gh_milestone_id INTEGER NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    archived        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE gh_items (
    id          TEXT PRIMARY KEY,
    gh_number   INTEGER NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    state       TEXT NOT NULL,
    closed_at   TEXT,
    due_at      TEXT,
    snoozed_until TEXT,
    project_id  TEXT REFERENCES gh_projects(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    archived    INTEGER NOT NULL DEFAULT 0,
    etag        TEXT
);

CREATE INDEX idx_gh_items_project   ON gh_items(project_id);
CREATE INDEX idx_gh_items_state     ON gh_items(state);
CREATE INDEX idx_gh_items_archived  ON gh_items(archived);
CREATE INDEX idx_gh_items_snoozed   ON gh_items(snoozed_until);

CREATE VIRTUAL TABLE gh_items_fts USING fts5(
    title, body,
    content='gh_items',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER gh_items_ai AFTER INSERT ON gh_items BEGIN
    INSERT INTO gh_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER gh_items_au AFTER UPDATE ON gh_items BEGIN
    INSERT INTO gh_items_fts(gh_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
    INSERT INTO gh_items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
END;
CREATE TRIGGER gh_items_ad AFTER DELETE ON gh_items BEGIN
    INSERT INTO gh_items_fts(gh_items_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
END;

CREATE TABLE gh_tags (
    id          TEXT PRIMARY KEY,
    gh_label_id INTEGER NOT NULL UNIQUE,
    name        TEXT NOT NULL UNIQUE
);

CREATE TABLE gh_item_tags (
    item_id TEXT NOT NULL REFERENCES gh_items(id) ON DELETE CASCADE,
    tag_id  TEXT NOT NULL REFERENCES gh_tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE gh_dependencies (
    blocker_id TEXT NOT NULL REFERENCES gh_items(id) ON DELETE CASCADE,
    blocked_id TEXT NOT NULL REFERENCES gh_items(id) ON DELETE CASCADE,
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id <> blocked_id)
);
CREATE INDEX idx_gh_deps_blocked ON gh_dependencies(blocked_id);
CREATE INDEX idx_gh_deps_blocker ON gh_dependencies(blocker_id);

CREATE TABLE gh_sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
