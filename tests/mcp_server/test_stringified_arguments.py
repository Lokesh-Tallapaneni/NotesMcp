"""Some MCP clients send lists as JSON text and true/false as words; writes still refuse words."""

from __future__ import annotations

from typing import Any

import pytest

from tests.mcp_server._helpers import make_server, make_service, mcp_call


async def _server():  # type: ignore[no-untyped-def]
    server = await make_server(await make_service())
    await mcp_call(server, "create_item", title="tagged", tags=["work"])
    await mcp_call(server, "create_item", title="Pay rent", is_task=True)
    return server


async def _raw(server: Any, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    response = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    result: dict[str, Any] = response["result"]
    return result


async def test_a_list_sent_as_json_text_is_read_as_the_list() -> None:
    server = await _server()
    out = await mcp_call(server, "find_items", tags='["work"]')
    assert [i["title"] for i in out["items"]] == ["tagged"]


async def test_tags_sent_as_json_text_are_stored_as_tags() -> None:
    server = await _server()
    made = await mcp_call(server, "create_item", title="sent as text", tags='["home"]')
    out = await mcp_call(server, "find_items", tags=["home"])
    assert [i["id"] for i in out["items"]] == [made["id"]]


@pytest.mark.parametrize("word", ["true", "True", "yes", "1"])
async def test_a_word_for_true_filters_like_true(word: str) -> None:
    server = await _server()
    out = await mcp_call(server, "find_items", is_task=word)
    assert [i["title"] for i in out["items"]] == ["Pay rent"]


async def test_an_unknown_word_for_a_filter_is_refused() -> None:
    server = await _server()
    result = await _raw(server, "find_items", {"is_task": "maybe"})
    assert result["isError"] is True
    assert "expected a boolean" in result["content"][0]["text"]


@pytest.mark.parametrize("word", ["yes", "true"])
async def test_a_word_for_done_on_a_write_is_refused_and_the_task_is_untouched(
    word: str,
) -> None:
    server = await _server()
    task = (await mcp_call(server, "find_items", is_task=True))["items"][0]
    result = await _raw(server, "update_item", {"item_id": task["id"], "done": word})
    assert result["isError"] is True
    after = (await mcp_call(server, "find_items", is_task=True))["items"][0]
    assert after["done"] is False
