-- Migration 0036: user-defined record types, their records, references and links to items.

CREATE TABLE IF NOT EXISTS record_types (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    name           TEXT NOT NULL,
    purpose        TEXT NOT NULL DEFAULT '',
    schema_json    TEXT NOT NULL,
    summary_fields TEXT NOT NULL DEFAULT '[]',
    key_fields     TEXT NOT NULL DEFAULT '[]',
    mode           TEXT NOT NULL CHECK (mode IN ('report', 'enforce')),
    version        INTEGER NOT NULL DEFAULT 1,
    archived       INTEGER NOT NULL DEFAULT 0,
    created_by     TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_record_types_name
    ON record_types (project_id, lower(name)) WHERE archived = 0;

CREATE TABLE IF NOT EXISTS record_type_versions (
    type_id     TEXT NOT NULL REFERENCES record_types (id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    schema_json TEXT NOT NULL,
    summary     TEXT NOT NULL,
    author      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (type_id, version)
);

CREATE TABLE IF NOT EXISTS records (
    id                TEXT PRIMARY KEY,
    type_id           TEXT NOT NULL REFERENCES record_types (id),
    project_id        TEXT NOT NULL,
    data_json         TEXT NOT NULL,
    key_norm          TEXT,
    archived          INTEGER NOT NULL DEFAULT 0,
    validated_version INTEGER NOT NULL,
    created_by        TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

-- Archived records keep their key, so a new record cannot silently reuse it.
CREATE UNIQUE INDEX IF NOT EXISTS idx_records_key
    ON records (type_id, key_norm) WHERE key_norm IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_records_type ON records (type_id, archived, created_at);

CREATE TABLE IF NOT EXISTS record_refs (
    record_id TEXT NOT NULL REFERENCES records (id) ON DELETE CASCADE,
    field     TEXT NOT NULL,
    target_id TEXT NOT NULL,
    PRIMARY KEY (record_id, field, target_id)
);

CREATE INDEX IF NOT EXISTS idx_record_refs_target ON record_refs (target_id);

CREATE TABLE IF NOT EXISTS record_item_links (
    record_id  TEXT NOT NULL REFERENCES records (id) ON DELETE CASCADE,
    item_id    TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    link_type  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (record_id, item_id, link_type)
);

CREATE INDEX IF NOT EXISTS idx_record_item_links_item ON record_item_links (item_id);
