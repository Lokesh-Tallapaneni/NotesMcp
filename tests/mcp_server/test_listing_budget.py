"""The MCP tool listing stays inside a size budget, so new tools do not bloat every session.

Sizes are characters of compact JSON (``scripts/tool_listing_report.py`` prints them per tool).
"""

from __future__ import annotations

import json
from typing import Any

from tests.mcp_server._helpers import make_server, make_service

# Raised by 200 when agents gained a one-line card (about) on register_agent and list_agents, and
# by 50 when send_message named the waiting_for_usage_limit status, and by 350 when the tag rename,
# merge and delete answers gained change_id (the change that undoes them), and to 102,600 when
# item answers gained archived_at (when the item was archived, which the purge countdown runs from),
# and to 103,850 when item answers gained number and ref (the short id people quote, #123), and to
# 104,100 when bulk_update_items gained assign, set_priority, plan and pin (one call, not 2N), and
# to 104,600 when write_record, comment_record and bulk_update_items took idempotency_key (an
# agent's retry writes once), and to 105,000 when list_sources and list_record_types answered the
# shared page envelope (items, next_cursor, limit, total) like every other list, and to 105,400
# when closed value sets became enums (the prose lists they replaced were shorter than the enums),
# and down to 102,700 when get_today folded into get_agent_context (102,244 measured),
# and to 101,500 when get_stats folded into summarize_items' day dimensions (101,067),
# and to 100,300 when get_health and check_source_health folded into list_sources and get_source,
# and to 99,100 when drain_messages folded into receive_messages (98,683 measured),
# and down to 96,400 when the record link and comment tools and archive_project folded into
# create_link, delete_link, create_comment and update_project (95,999 measured),
# and to 101,700 when text search left find_items for its own search_items: find_items went
# from 7,558 to 7,170 and search_items is 5,746, 4,462 of it the item list output schema the
# two share (101,269 measured), and to 101,900 when list_activity gained who and op, so
# Activity's Who tab and action list filter the whole log on the server (101,813 measured),
# and down to 101,200 when rename_tag and merge_tags became update_tag (101,075 measured),
# and to 100,000 when create_dependency and delete_dependency became link_type=blocks on
# create_link and delete_link (99,925 measured), and to 99,200 when get_project became
# list_projects(ids=...) (99,085 measured), and to 96,700 when get_item_relationships left
# (get_item answers the same relationships; 96,607 measured), and to 96,600 when get_source
# became list_sources(source=, live=), each row gaining its rate-limit fields (96,511), and
# to 95,800 when create_comment and update_comment became write_comment (95,720 measured),
# and to 99,400 when record types became MCP tools so an agent can design its own schemas:
# create_record_type and update_record_type, no new route (99,311 measured), and to 106,000
# for record comments, project updates and item attachments as tools (list_record_comments,
# list_project_updates, post_project_update, list_item_attachments, delete_attachment) and
# write_comment deleting and restoring (105,874 measured), to 106,500 when update_record_type
# took renames, removed_values and expected_version, so an edit loses no record's values (106,427),
# and to 116,000 for the four automation tools agents draft with (automation_catalog,
# find_automations, write_automation, try_automation), and to 118,500 when an automation could ask
# an agent, not only send a message (118,144 measured), and down to 114,500 when answer schemas
# lost their defaults and wrote a nullable value as a list of types (118,152 to 108,860), with
# edit_body, read_attachment, gather_context and get_item's outline, section and links added, and
# create_tag, get_record_type and list_record_comments folded into others (114,034 measured),
# and to 115,000 when gather_context took steps and named headings, sync times and record types,
# and get_item took the lookups by ids and external_id from find_items (114,873 measured).
LISTING_MAX_CHARS = 115_000
RECORD_TOOLS = {
    "list_record_types",
    "create_record_type",
    "update_record_type",
    "find_records",
    "write_record",
    "bulk_records",
}
RECORD_TOOL_MAX_CHARS = 3_500
NEW_TOOL_MAX_CHARS = 3_000

# Ceiling per tool: its measured size plus about 5%, rounded up to 50; unlisted tools get
# NEW_TOOL_MAX_CHARS. Re-measured when generated schema titles were dropped (-12,000 chars), and
# for the idempotency_key and expected_updated_at arguments API v2 added to five tools, and for
# the paging fields (next_cursor, limit, total) four list tools gained in API v2. Re-measured
# again when API v2 split the manage_* and detail= multiplexers into resource tools and gave
# every tool a title (Veloce lists it twice, as title and annotations.title): 76.5k to 86.6k.
# get_today and get_review re-measured for the bucket, cursor and per-bucket next_cursor fields.
# Veloce 0.24's closed input schemas add `"additionalProperties":false` (29 chars) to every tool:
# +1,508 in all; the cap and the three ceilings it crossed were raised by that much.
# Item answers gained priority, repeat, plan and plan_evening (A-B3): about +260 on each of
# the nine tools that return items, +2,350 in all; those ceilings and the cap re-measured.
# get_record_type answers shown_fields, the fields a compact row carries (C-B2): 1,363.
# A bulk result names a repeating task's next due day (next_due, A-B2) and an empty search
# counts its hidden matches (hidden_matches, B-B1): bulk_update_items 4,289, find_items 7,157.
# list_project_people (with can_add and its page fields) and assignee_id on item answers took
# the full listing to 95,182.
# get_agent_context answers the calling key's limits (scoped keys), kept a plain object so it
# costs one property: the full listing to 95,274.
# get_record_type answers filterable and sortable, what a records table offers (1,538), and the
# find_records description names the sortable fields and ne's empty-field rule: 95,508 in all.
# bulk_records (one action on many records, #13) took the full listing to about 98,300.
# Kept comments (#8): edit_comment and comment_record, and id, author_kind, edited and editable on
# every comment answer, took the full listing to 100,438.
# find_records include=["violations"] (which rows break a rule, for the records table) took it to
# 100,684.
# list_links says whether each other item is a task and done (item_is_task, item_done, B6):
# 1,787, the full listing 100,835.
# Item answers say when an item was archived (archived_at): create_item 3,212, import_item 2,508,
# get_today 3,716, get_review 3,601, the full listing 102,541.
# Item answers carry their short id (number, ref): get_item 5,553, update_item 4,950,
# duplicate_item 2,785, find_items 7,558, get_agent_context 5,313, the full listing 103,783.
TOOL_MAX_CHARS = {
    "ack_messages": 1_100,
    # the agents an automation can ask, beside the channels (3,227), and what each is given
    "automation_catalog": 3_400,
    "try_automation": 3_550,
    "broadcast_message": 950,
    "bulk_records": 3_000,
    "bulk_update_items": 5_000,
    "create_item": 3_550,  # repeat joined the create (XL-002): 3,507
    "create_link": 1_850,  # link_type=blocks, the dependency, with expected_updated_at
    "create_project": 1_300,
    "delete_link": 950,  # link_type is an enum; blocks removes a dependency
    "delete_tag": 700,
    "duplicate_item": 2_950,
    "find_items": 6_600,
    "search_items": 6_050,
    # fit: the rows that fit the size cap instead of an error (C-B18).
    "find_records": 2_500,
    "get_agent_context": 7_250,  # its source cards carry the rate-limit fields (6,873)
    "get_current_agent": 900,
    "get_item": 7_000,  # with the lookups by ids and external_id (6,932 measured)
    "get_review": 3_800,
    "import_item": 2_650,
    "list_activity": 3_050,  # the change log with item, review, day, who and op filters
    "list_agents": 1_450,
    "list_comments": 1_650,  # gained the cursor argument when kept threads began to page
    "list_links": 1_850,
    "list_messages": 1_650,
    "list_projects": 1_850,  # ids: projects by id, which get_project did
    "list_record_types": 2_600,  # with type_name one type in full, which get_record_type did
    "list_sources": 3_000,  # the page, database, instance_id, rate limits; source and live
    "list_tags": 1_250,
    "receive_messages": 2_000,  # max_messages and truncated, from drain_messages
    "register_agent": 1_600,
    "send_message": 1_650,
    "summarize_items": 1_750,  # group_by is an enum
    "sync_sources": 1_450,
    "update_tag": 1_000,  # rename_tag and merge_tags in one (938 measured)
    # create_comment, update_comment as comment_id (1,606), and deleting and restoring as
    # deleted, on items and records (1,826)
    "write_comment": 1_950,
    "update_item": 5_200,
    "update_project": 2_050,
    "write_record": 2_000,
}


def _size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":")))


async def _listed_tools() -> list[dict[str, Any]]:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    tools: list[dict[str, Any]] = resp["result"]["tools"]
    return tools


async def test_tools_list_stays_within_budget() -> None:
    tools = await _listed_tools()
    assert _size(tools) <= LISTING_MAX_CHARS


async def test_each_tool_stays_within_its_own_budget() -> None:
    tools = await _listed_tools()
    over = {
        t["name"]: _size(t)
        for t in tools
        if _size(t) > TOOL_MAX_CHARS.get(t["name"], NEW_TOOL_MAX_CHARS)
    }
    assert not over, f"tools over their listing budget (chars): {over}"


async def test_each_record_tool_entry_is_small() -> None:
    tools = await _listed_tools()
    record_tools = [t for t in tools if t["name"] in RECORD_TOOLS]
    assert all(_size(t) <= RECORD_TOOL_MAX_CHARS for t in record_tools)


async def test_every_tool_input_schema_is_closed() -> None:
    """A strict client learns from the schema that an unknown argument is refused."""
    tools = await _listed_tools()
    open_schemas = [
        t["name"] for t in tools if t["inputSchema"].get("additionalProperties") is not False
    ]
    assert open_schemas == []
