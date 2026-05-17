CREATE TABLE projects (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    parent_id       TEXT REFERENCES projects(id) ON DELETE SET NULL,
    archived        BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_projects_parent ON projects(parent_id);

CREATE TABLE tags (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE
);

CREATE TABLE items (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    body            TEXT NOT NULL DEFAULT '',
    is_task         BOOLEAN NOT NULL DEFAULT FALSE,
    done            BOOLEAN NOT NULL DEFAULT FALSE,
    done_at         TIMESTAMPTZ,
    due_at          TIMESTAMPTZ,
    snoozed_until   TIMESTAMPTZ,
    project_id      TEXT REFERENCES projects(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL,
    archived        BOOLEAN NOT NULL DEFAULT FALSE,
    search_tsv      tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(body, '')),  'B')
    ) STORED
);

CREATE INDEX idx_items_project        ON items(project_id);
CREATE INDEX idx_items_due            ON items(due_at);
CREATE INDEX idx_items_snoozed        ON items(snoozed_until);
CREATE INDEX idx_items_archived       ON items(archived);
CREATE INDEX idx_items_search_tsv     ON items USING GIN (search_tsv);

CREATE TABLE item_tags (
    item_id         TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    tag_id          TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE dependencies (
    blocker_id      TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    blocked_id      TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id <> blocked_id)
);
CREATE INDEX idx_deps_blocked ON dependencies(blocked_id);
CREATE INDEX idx_deps_blocker ON dependencies(blocker_id);
