-- Drop the UNIQUE constraint on nt_projects.name; project names need not be globally unique.
CREATE TABLE nt_projects_new (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    parent_id   TEXT REFERENCES nt_projects_new(id) ON DELETE SET NULL,
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

INSERT INTO nt_projects_new SELECT id, name, parent_id, archived, created_at, updated_at
FROM nt_projects;

DROP TABLE nt_projects;

ALTER TABLE nt_projects_new RENAME TO nt_projects;
