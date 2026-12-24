-- Migration 0085: a key's action list follows the renamed and merged tools. The project-update
-- routes became MCP tools as list_project_updates and post_project_update, and replacing a
-- record type's definition is update_record_type (the PUT route is gone). Each name is quoted,
-- so a name inside another is untouched; a key that held both record-type names drops the old
-- one first (lists are json.dumps output, ", " between names), so update_record_type is listed
-- once.
UPDATE api_key_limits SET actions = REPLACE(actions, '"list_updates"', '"list_project_updates"')
    WHERE actions LIKE '%"list_updates"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"post_update"', '"post_project_update"')
    WHERE actions LIKE '%"post_update"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "replace_record_type"', ''), '"replace_record_type", ', '')
    WHERE actions LIKE '%"replace_record_type"%' AND actions LIKE '%"update_record_type"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"replace_record_type"', '"update_record_type"')
    WHERE actions LIKE '%"replace_record_type"%';
