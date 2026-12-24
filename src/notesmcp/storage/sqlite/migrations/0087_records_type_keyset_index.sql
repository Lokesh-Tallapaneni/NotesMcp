-- Migration 0087: a record-type edit pages the type's records by (created_at, id); the type index
-- (type_id, archived, created_at) puts archived between the type and that order, so the read
-- sorted every record of the type. This index serves the keyset page directly.
CREATE INDEX IF NOT EXISTS idx_records_type_keyset ON records (type_id, created_at, id);
