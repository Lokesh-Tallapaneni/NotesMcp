-- Migration 0047: a synced item's assignee is the one its source gives it (the cached payload);
-- the free-text overrides an older server kept beside synced items would hide every upstream
-- change, so only local items keep theirs. The bodies already cached are indexed for mention:
-- searches by UnifiedCache._run_migration_sql after this file runs.

DELETE FROM item_assignees
WHERE item_id IN (SELECT id FROM items WHERE source <> 'local');
