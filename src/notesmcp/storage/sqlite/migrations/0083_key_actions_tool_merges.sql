-- Migration 0083: a key's action list follows the merged tools. Renaming and merging a tag is
-- update_tag, posting a comment is write_comment (which also edits one by comment_id), and a
-- dependency is a link of type blocks (create_link / delete_link).
-- Each name is quoted, so a name inside another is untouched. A key that held both tag names
-- drops merge_tags first (lists are json.dumps output, ", " between names), so update_tag is
-- listed once.
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "merge_tags"', ''), '"merge_tags", ', '')
    WHERE actions LIKE '%"merge_tags"%' AND actions LIKE '%"rename_tag"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"rename_tag"', '"update_tag"')
    WHERE actions LIKE '%"rename_tag"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"merge_tags"', '"update_tag"')
    WHERE actions LIKE '%"merge_tags"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"create_comment"', '"write_comment"')
    WHERE actions LIKE '%"create_comment"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "create_dependency"', ''), '"create_dependency", ', '')
    WHERE actions LIKE '%"create_dependency"%' AND actions LIKE '%"create_link"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"create_dependency"', '"create_link"')
    WHERE actions LIKE '%"create_dependency"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "delete_dependency"', ''), '"delete_dependency", ', '')
    WHERE actions LIKE '%"delete_dependency"%' AND actions LIKE '%"delete_link"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"delete_dependency"', '"delete_link"')
    WHERE actions LIKE '%"delete_dependency"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "get_item_relationships"', ''), '"get_item_relationships", ', '')
    WHERE actions LIKE '%"get_item_relationships"%' AND actions LIKE '%"get_item"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"get_item_relationships"', '"get_item"')
    WHERE actions LIKE '%"get_item_relationships"%';
-- Archiving a record or a type is a field of its update; one action covers both ways, as for items.
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "restore_record"', ''), '"restore_record", ', '')
    WHERE actions LIKE '%"restore_record"%' AND actions LIKE '%"archive_record"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"restore_record"', '"archive_record"')
    WHERE actions LIKE '%"restore_record"%';
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "restore_record_type"', ''), '"restore_record_type", ', '')
    WHERE actions LIKE '%"restore_record_type"%' AND actions LIKE '%"archive_record_type"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"restore_record_type"', '"archive_record_type"')
    WHERE actions LIKE '%"restore_record_type"%';
-- Emptying the archive is the purge route with all.
UPDATE api_key_limits SET actions = REPLACE(REPLACE(actions, ', "empty"', ''), '"empty", ', '')
    WHERE actions LIKE '%"empty"%' AND actions LIKE '%"delete_for_good"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"empty"', '"delete_for_good"')
    WHERE actions LIKE '%"empty"%';
