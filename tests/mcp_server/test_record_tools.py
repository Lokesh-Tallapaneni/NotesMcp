"""The four record tools over MCP, and that every surface returns the same errors."""

from __future__ import annotations

import json
from typing import Any

import pytest
from veloce.contrib.mcp.server import MCPServer
from veloce.testclient import AsyncTestClient

from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import record_types
from notesmcp.web.app import create_app
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call
from tests.records_shapes import job_types

H = {"X-Requested-With": "NotesMCP"}
TOOLS = {
    "list_record_types",
    "get_record_type",
    "find_records",
    "write_record",
    "bulk_records",
}
READER = Actor(prefix="nmk_reader", label="reader", scope="read")


async def _setup() -> tuple[Any, MCPServer, str]:
    svc = await make_service()
    server = await make_server(svc)
    project = str((await svc.create_project("Jobs")).id)
    for name in ("Company", "Contact", "Job"):
        await record_types.define_type(svc, project, job_types()[name], author="tester")
    return svc, server, project


async def _raw(server: MCPServer, tool: str, **arguments: Any) -> tuple[bool, dict[str, Any]]:
    response = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    result = response["result"]
    return bool(result.get("isError")), json.loads(result["content"][0]["text"])


async def test_the_record_tools_are_listed_and_no_other_record_tool() -> None:
    server = await make_server(await make_service())
    listing = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    names = {tool["name"] for tool in listing["result"]["tools"]}
    assert names >= TOOLS
    assert {name for name in names if "record" in name} == TOOLS


async def test_write_then_find_through_mcp() -> None:
    _, server, project = await _setup()
    made = await mcp_call(
        server,
        "write_record",
        project_id=project,
        type_name="Company",
        values={"name": "Google"},
        upsert=True,
    )
    assert made["created"] is True and made["record"]["name"] == "Google"
    found = await mcp_call(server, "find_records", project_id=project, type_name="Company")
    assert found["total"] == 1 and found["items"][0]["name"] == "Google"
    described = await mcp_call(server, "list_record_types", project_id=project)
    assert [t["name"] for t in described["items"]] == ["Company", "Contact", "Job"]
    detail = await mcp_call(server, "get_record_type", project_id=project, type_name="Job")
    assert detail["name"] == "Job" and detail["key_fields"] == ["company", "title"]


async def test_the_link_tools_link_and_unlink_a_record_and_a_note() -> None:
    svc, server, project = await _setup()
    made = await mcp_call(
        server, "write_record", project_id=project, type_name="Company", values={"name": "G"}
    )
    note = str((await svc.add_item(title="notes")).id)
    record_id = made["record"]["id"]
    linked = await mcp_call(server, "create_link", from_record_id=record_id, to_item_id=note)
    assert linked == {
        "from_item_id": None,
        "from_record_id": record_id,
        "to_item_id": note,
        "link_type": "related_to",
    }
    assert len(await svc.cache.records.list_record_item_links(record_id)) == 1
    await mcp_call(
        server, "delete_link", from_record_id=record_id, to_item_id=note, link_type="related_to"
    )
    assert await svc.cache.records.list_record_item_links(record_id) == []


@pytest.mark.parametrize(
    "sources",
    [{}, {"from_item_id": "a", "from_record_id": "b"}],
    ids=["neither", "both"],
)
async def test_a_link_comes_from_exactly_one_item_or_record(sources: dict[str, str]) -> None:
    _, server, _ = await _setup()
    with pytest.raises(McpToolError) as raised:
        await mcp_call(server, "create_link", to_item_id="c", **sources)
    assert raised.value.code == "validation" and "exactly one" in raised.value.message


async def test_create_comment_comments_on_a_record() -> None:
    _, server, project = await _setup()
    made = await mcp_call(
        server, "write_record", project_id=project, type_name="Company", values={"name": "G"}
    )
    record_id = made["record"]["id"]
    posted = await mcp_call(server, "create_comment", record_id=record_id, body="Called them")
    assert posted["body"] == "Called them" and posted["editable"] is True
    with pytest.raises(McpToolError) as raised:
        await mcp_call(server, "create_comment", item_id="x", record_id=record_id, body="Both")
    assert raised.value.code == "validation" and "exactly one" in raised.value.message


async def test_write_record_tool_refuses_a_read_only_key() -> None:
    _, server, project = await _setup()
    with acting_as(READER), pytest.raises(McpToolError) as raised:
        await mcp_call(
            server, "write_record", project_id=project, type_name="Company", values={"name": "G"}
        )
    assert raised.value.code == "insufficient_scope"
    with acting_as(READER):
        found = await mcp_call(server, "find_records", project_id=project, type_name="Company")
    assert found["total"] == 0


async def test_find_records_cap_is_a_tool_error_over_mcp() -> None:
    svc, server, project = await _setup()
    for index in range(3):
        await mcp_call(
            server,
            "write_record",
            project_id=project,
            type_name="Company",
            values={"name": f"Company {index}"},
        )
    svc.settings.records_max_response_chars = 50
    with pytest.raises(McpToolError) as refused:
        await mcp_call(server, "find_records", project_id=project, type_name="Company")
    assert refused.value.code == "page_too_large"


async def test_ui_route_api_and_mcp_return_identical_errors_for_the_same_invalid_record() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project = await _define_jobs(svc)
    values = {"title": "t" * 500, "company": 5, "status": "maybe", "colour": "red"}
    body = {"project_id": project, "type_name": "Job", "values": values}
    async with AsyncTestClient(create_app(service=svc)) as http:
        response = await http.post("/api/v1/records", json=body, headers=H)
    assert response.status_code == 422
    is_error, payload = await _raw(
        server, "write_record", project_id=project, type_name="Job", values=values
    )
    assert is_error is True
    assert response.json()["details"]["errors"] == payload["details"]["errors"]
    assert len(payload["details"]["errors"]) >= 3


async def _define_jobs(svc: Any) -> str:
    project = str((await svc.create_project("Parity")).id)
    for name in ("Company", "Contact", "Job"):
        await record_types.define_type(svc, project, job_types()[name], author="tester")
    return project
