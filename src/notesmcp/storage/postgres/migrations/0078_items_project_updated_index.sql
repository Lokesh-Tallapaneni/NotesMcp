-- Migration 0078: items by project and last change, so the sidebar's project order reads each
-- project's latest change from the index instead of grouping every item. It replaces the
-- project-only index, whose lookups it also serves.
CREATE INDEX IF NOT EXISTS idx_items_project_updated ON items (project_id, updated_at);
DROP INDEX IF EXISTS idx_items_project;
