-- Migration 0034: drop the item triggers the standalone notes app created.
--
-- A database that began as that app has items_ai, items_au and items_ad on `items`, which write to
-- items_fts. Migration 0013 dropped items_fts (items_search replaced it) but only the triggers named
-- items_fts_*, so on such a database every insert, update and delete failed with "no such table:
-- items_fts". items_search is kept in step by the items_search_* triggers, so nothing replaces these.

DROP TRIGGER IF EXISTS items_ai;
DROP TRIGGER IF EXISTS items_au;
DROP TRIGGER IF EXISTS items_ad;
