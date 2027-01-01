"""Short tool descriptions still carry the facts that prevent real mistakes."""

from __future__ import annotations

import re
from typing import Any

import pytest

from notesmcp.agents.mcp_instructions import INSTRUCTIONS, NOTES_INSTRUCTIONS
from notesmcp.mcp_surface import CORE_TOOLS, MESSAGING_TOOLS
from tests.mcp_server._helpers import make_server, make_service, mcp_call

MUST_MENTION: dict[str, tuple[str, ...]] = {
    "find_items": (
        "cursor=next_cursor",
        "next_cursor is null",
        "archived and snoozed",
        "get_item(ids",
    ),
    "update_item": ("null to clear", "force=true", "409"),
    "create_item": ("idempotency_key", "409"),
    "write_comment": ("idempotency_key", "409", "local one is kept here", "comment_id"),
    "create_project": ("idempotency_key", "409"),
    "update_project": ("null clears", "409"),
    "create_link": ("blocks", "cycles", "409"),
    "get_item": ("root blockers", "what is holding up", "view=outline", "body_truncated"),
    "edit_body": ("expected_updated_at", "409", "find_replace", "replace_all"),
    "delete_tag": ("removed from every item", "refused"),
    "bulk_update_items": ("1000", "query.limit", "skipped"),
    "list_projects": ("next_cursor", "until it is null"),
    "list_tags": ("next_cursor", "until it is null"),
    "list_links": ("next_cursor",),
    "sync_sources": ("running", "wait=false", "admin key"),
    "list_sources": ("live=true", "admin key"),
    "ack_messages": ("backpressure",),
    # Reading never consumes, so an agent must know to ack.
    "receive_messages": (
        "blocks",
        "max 60",
        "next_cursor",
        "never consumes",
        "ack_messages",
        "truncated=true",
    ),
    "get_current_agent": ("review",),
    # The done window is calendar days in the server's zone, not a rolling 24 h.
    "get_agent_context": ("recently_done (since the start of yesterday)", "next_cursor"),
    # still_open is every open task, not only the ones from the window.
    "get_review": ("still_open (every open task)", "stale (open tasks not changed since"),
}

INSTRUCTIONS_MUST_MENTION = (
    "cursor=next_cursor",
    "time zone",
    "idempotency_key",
    "expected_updated_at",
    "409",
    # The owner says Keep and Undo; agents should not read them as other actions.
    "Keep and Undo",
    "due is its deadline",
)


# `tool(arg=...)` or `tool(arg=..., other=...)` as the prose shows a call.
_CALL = re.compile(r"`([a-z_]+)\(([^`)]*)\)`")


async def _input_names() -> dict[str, set[str]]:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    return {t["name"]: set(t["inputSchema"].get("properties", {})) for t in resp["result"]["tools"]}


def _wrong_calls(text: str, inputs: dict[str, set[str]]) -> list[str]:
    """Each `tool(arg=...)` in ``text`` whose tool or argument does not exist."""
    wrong = []
    for tool, args in _CALL.findall(text):
        if tool not in inputs:
            wrong.append(f"{tool}: no such tool")
            continue
        for name in re.findall(r"([a-z_]+)=", args):
            if name not in inputs[tool]:
                wrong.append(f"{tool}({name}=): takes {sorted(inputs[tool])}")
    return wrong


async def test_every_call_the_prose_shows_names_a_real_tool_and_argument() -> None:
    inputs = await _input_names()
    server = await make_server(await make_service())
    welcome = (await mcp_call(server, "register_agent", display_name="Probe"))["welcome"]
    texts = {"instructions": INSTRUCTIONS, "welcome": welcome, **await _descriptions()}
    shown = sum(len(_CALL.findall(text)) for text in texts.values())
    wrong = {where: bad for where, text in texts.items() if (bad := _wrong_calls(text, inputs))}
    assert shown >= 10
    assert wrong == {}


async def _descriptions() -> dict[str, str]:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    tools: list[dict[str, Any]] = resp["result"]["tools"]
    return {t["name"]: t.get("description") or "" for t in tools}


@pytest.mark.parametrize("tool", sorted(MUST_MENTION))
async def test_description_keeps_the_facts_that_matter(tool: str) -> None:
    description = (await _descriptions())[tool].lower()
    missing = [p for p in MUST_MENTION[tool] if p.lower() not in description]
    assert not missing, f"{tool} description lost {missing}"


def test_instructions_keep_the_shared_rules() -> None:
    missing = [p for p in INSTRUCTIONS_MUST_MENTION if p not in INSTRUCTIONS]
    assert not missing, f"serverInfo.instructions lost {missing}"


@pytest.mark.parametrize(
    ("text", "published"),
    [(NOTES_INSTRUCTIONS, CORE_TOOLS), (INSTRUCTIONS, CORE_TOOLS | MESSAGING_TOOLS)],
    ids=["core", "core with messaging"],
)
def test_the_instructions_name_only_published_tools(text: str, published: frozenset[str]) -> None:
    named = {
        re.match(r"[a-z_]+", token).group(0)  # type: ignore[union-attr]
        for token in re.findall(r"`([a-z_][^`]*)`", text)
    }
    assert sorted(named - published) == []


async def test_a_core_description_marks_a_tool_core_lacks() -> None:
    """A core tool may name a full-only tool only as '(full toolset only)' (D25)."""
    descriptions = await _descriptions()
    unmarked = [
        (tool, other)
        for tool in sorted(CORE_TOOLS)
        for other in sorted(set(descriptions) - CORE_TOOLS)
        for found in re.finditer(rf"\b{other}\b", descriptions[tool])
        if "(full toolset only)" not in descriptions[tool][found.end() : found.end() + 40]
    ]
    assert unmarked == []
