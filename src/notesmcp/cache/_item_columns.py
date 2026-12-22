"""The columns every item read selects beside the row's own: assignees, archive date, number."""

from __future__ import annotations

from notesmcp.cache._item_numbers import NUMBER
from notesmcp.cache._purge import ARCHIVED_AT
from notesmcp.cache._types import SYNCED_ASSIGNEE_ID_SQL, SYNCED_ASSIGNEE_SQL

# A local item's free-text assignee lives beside it (item_assignees); one primary-key lookup a row.
LOCAL_ASSIGNEE = (
    "(SELECT assignee FROM item_assignees a WHERE a.item_id = items.id) AS local_assignee"
)
ASSIGNEES = (
    f"{LOCAL_ASSIGNEE}, {SYNCED_ASSIGNEE_SQL.format(p='items.')} AS synced_assignee, "
    f"{SYNCED_ASSIGNEE_ID_SQL.format(p='items.')} AS synced_assignee_id"
)
ROW_EXTRAS = f"{ASSIGNEES}, {ARCHIVED_AT}, {NUMBER}"
# Every column but body and raw_payload: list read models never show them, and loading thousands
# of bodies is most of a list's cost.
SUMMARY_COLUMNS = (
    "id, source, external_id, external_url, title, is_task, done, done_at, due_at, "
    "snoozed_until, project_id, assigned_to_me, archived, created_at, updated_at, "
    "parent_item_id, is_placeholder, " + ROW_EXTRAS
)
