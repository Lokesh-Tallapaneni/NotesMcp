-- Migration 0084: a file that began as the standalone app had idx_items_snoozed on the raw
-- column, so 0031's CREATE INDEX IF NOT EXISTS left the snooze filters, which compare
-- julianday(snoozed_until), without an index. It is rebuilt here. The standalone app's other
-- indexes that no query uses (the raw due date, archived alone, and two on dependencies that
-- the primary key and idx_dependencies_blocked cover) are dropped, so an old file matches a
-- new one. A file that began unified only rebuilds the snooze index.
DROP INDEX IF EXISTS idx_items_snoozed;
CREATE INDEX idx_items_snoozed ON items(julianday(snoozed_until));
DROP INDEX IF EXISTS idx_items_due;
DROP INDEX IF EXISTS idx_items_archived;
DROP INDEX IF EXISTS idx_deps_blocked;
DROP INDEX IF EXISTS idx_deps_blocker;
