-- Migration 0075: task statuses and item authors are read through find_items (with_status,
-- with_author), so a key's action list that named the removed routes names find_items instead.
UPDATE api_key_limits SET actions = REPLACE(actions, '"api_task_statuses"', '"find_items"')
    WHERE actions LIKE '%"api_task_statuses"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"api_item_authors"', '"find_items"')
    WHERE actions LIKE '%"api_item_authors"%';
