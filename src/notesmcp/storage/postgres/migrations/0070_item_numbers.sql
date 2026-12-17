-- Migration 0070 (Postgres): a short number for every item (#123), like an issue tracker's. Numbers come
-- from a counter the cache takes one from as it inserts an item, never MAX + 1, so a deleted
-- item's number is never given to another. IF NOT EXISTS keeps the migration safe to run again;
-- existing items are numbered oldest first.
CREATE TABLE IF NOT EXISTS item_number_next (
    id   INTEGER PRIMARY KEY CHECK (id = 1),
    next INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS item_numbers (
    item_id TEXT PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    number  INTEGER NOT NULL UNIQUE
);
-- The counter row is made with the first number, so an empty database stays empty (db copy
-- needs an empty target); without it the next number is MAX + 1.
INSERT INTO item_numbers (item_id, number)
SELECT id, COALESCE(
           (SELECT next FROM item_number_next WHERE id = 1),
           (SELECT COALESCE(MAX(number), 0) + 1 FROM item_numbers)
       ) + ROW_NUMBER() OVER (ORDER BY created_at, id) - 1
FROM items WHERE id NOT IN (SELECT item_id FROM item_numbers);
INSERT INTO item_number_next (id, next)
SELECT 1, MAX(number) + 1 FROM item_numbers WHERE 1 = 1 HAVING COUNT(*) > 0
ON CONFLICT (id) DO UPDATE SET next = excluded.next WHERE item_number_next.next < excluded.next;
