-- Migration 0032: a local-only free-text assignee per item, kept beside it like plans and
-- priorities (a column after the body would make list reads touch body overflow pages).

CREATE TABLE IF NOT EXISTS item_assignees (
    item_id  TEXT PRIMARY KEY,
    assignee TEXT NOT NULL,
    set_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_item_assignees_name ON item_assignees(assignee COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_item_assignees_set_at ON item_assignees(set_at);
