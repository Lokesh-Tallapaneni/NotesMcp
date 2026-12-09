-- Migration 0046: the people of each project (assignee picker, @mentions) and which people each
-- item's body mentions. Synced rows come from the source after each sync; local rows are kept by
-- the owner and start as the names already assigned in that local project.

CREATE TABLE IF NOT EXISTS project_people (
    project_id   TEXT NOT NULL,
    person_id    TEXT NOT NULL,
    display_name TEXT NOT NULL,
    detail       TEXT,
    native_id    TEXT,
    origin       TEXT NOT NULL CHECK (origin IN ('source', 'local')),
    refreshed_at TEXT NOT NULL,
    PRIMARY KEY (project_id, person_id)
);

CREATE TABLE IF NOT EXISTS item_mentions (
    item_id   TEXT NOT NULL,
    person_id TEXT NOT NULL,
    PRIMARY KEY (item_id, person_id)
);

CREATE INDEX IF NOT EXISTS idx_item_mentions_person ON item_mentions(person_id);

INSERT OR IGNORE INTO project_people (project_id, person_id, display_name, origin, refreshed_at)
SELECT i.project_id, a.assignee, a.assignee, 'local', MAX(a.set_at)
FROM item_assignees a
JOIN items i ON i.id = a.item_id
JOIN projects p ON p.id = i.project_id
WHERE p.source = 'local'
GROUP BY i.project_id, a.assignee COLLATE NOCASE;
