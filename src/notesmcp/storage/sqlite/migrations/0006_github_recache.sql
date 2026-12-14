-- 0006_github_recache.sql
--
-- Bug 1 from docs/bug-review-verified.md: GitHub items used to be keyed by
-- bare issue number, which collided across repos (acme/foo#42 vs acme/bar#42).
-- The fix changes external_id to "{owner}/{repo}#{number}". To prevent the old
-- bad-keyed rows from sitting alongside the new well-keyed ones, this migration
-- drops cached github rows so the next sync repopulates them cleanly.
--
-- KNOWN DATA LOSS: any local-only state on github items (snooze_until,
-- archived, body edits the operator wrote via the dashboard) is destroyed by
-- this DELETE. The original bad-keyed rows were unreliable anyway (an item's
-- title/url could flip between repos on each sync), so the data was already
-- effectively corrupted. Operators on existing deployments will rebuild any
-- snooze/archive state on the first sync after this migration runs.

DELETE FROM items WHERE source = 'github';
