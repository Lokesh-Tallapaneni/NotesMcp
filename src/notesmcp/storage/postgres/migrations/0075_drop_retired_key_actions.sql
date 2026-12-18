-- Migration 0075: a key's action list drops the handlers that are no longer actions: the status
-- and author side reads folded into find_items, and the page helpers moved under /api/ui (read
-- by every key within its fence). A name is dropped, never mapped to a broader action, so no key
-- gains a right; a list may end up empty. Covers both JSON separators.
UPDATE api_key_limits SET actions = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(actions, '"api_task_statuses", ', ''), '"api_task_statuses",', ''), ', "api_task_statuses"', ''), ',"api_task_statuses"', ''), '"api_task_statuses"', '')
    WHERE actions LIKE '%"api_task_statuses"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(actions, '"api_item_authors", ', ''), '"api_item_authors",', ''), ', "api_item_authors"', ''), ',"api_item_authors"', ''), '"api_item_authors"', '')
    WHERE actions LIKE '%"api_item_authors"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(actions, '"api_graph_view", ', ''), '"api_graph_view",', ''), ', "api_graph_view"', ''), ',"api_graph_view"', ''), '"api_graph_view"', '')
    WHERE actions LIKE '%"api_graph_view"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(actions, '"api_tasks_by_project", ', ''), '"api_tasks_by_project",', ''), ', "api_tasks_by_project"', ''), ',"api_tasks_by_project"', ''), '"api_tasks_by_project"', '')
    WHERE actions LIKE '%"api_tasks_by_project"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(actions, '"parse_date", ', ''), '"parse_date",', ''), ', "parse_date"', ''), ',"parse_date"', ''), '"parse_date"', '')
    WHERE actions LIKE '%"parse_date"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(actions, '"search_record_text", ', ''), '"search_record_text",', ''), ', "search_record_text"', ''), ',"search_record_text"', ''), '"search_record_text"', '')
    WHERE actions LIKE '%"search_record_text"%';
