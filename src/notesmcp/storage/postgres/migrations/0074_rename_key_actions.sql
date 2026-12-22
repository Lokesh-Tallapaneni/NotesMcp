-- Migration 0074: a key's action list follows the tools it names. Commenting on a record is
-- create_comment, a comment edit is update_comment, restoring a project is archive_project
-- (update_project archived=false). Each name is quoted, so a name inside another is untouched.
UPDATE api_key_limits SET actions = REPLACE(actions, '"comment_record"', '"create_comment"')
    WHERE actions LIKE '%"comment_record"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"edit_comment"', '"update_comment"')
    WHERE actions LIKE '%"edit_comment"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"edit_record_comment"', '"update_record_comment"')
    WHERE actions LIKE '%"edit_record_comment"%';
UPDATE api_key_limits SET actions = REPLACE(actions, '"restore_project"', '"archive_project"')
    WHERE actions LIKE '%"restore_project"%';
