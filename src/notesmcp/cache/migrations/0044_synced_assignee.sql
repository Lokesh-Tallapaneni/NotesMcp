-- The assignee a source gave a synced item, read from the ItemMeta keys of its payload
-- (sources/_item_meta.py). A virtual column: list reads that leave raw_payload out still carry
-- it, and nothing parses the payload in Python to find it.
ALTER TABLE items ADD COLUMN synced_assignee TEXT GENERATED ALWAYS AS (
    CASE WHEN json_valid(raw_payload) THEN COALESCE(
        NULLIF(json_extract(raw_payload, '$.assignee.displayName'), ''),
        NULLIF(json_extract(raw_payload, '$.assignee.uniqueName'), '')
    ) END
) VIRTUAL;
