-- "Every weekday" never used an interval; stored keys like weekdays:5 are now refused on read,
-- so they become weekdays:1, which is how they always behaved (CORE-018).
UPDATE item_recurrence SET rule = 'weekdays:1' WHERE rule LIKE 'weekdays:%' AND rule <> 'weekdays:1';
