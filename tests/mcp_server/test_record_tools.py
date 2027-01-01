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
    "create_record_type",
    "update_record_type",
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
    assert "type" not in described
    one = await mcp_call(server, "list_record_types", project_id=project, type_name="Job")
    assert [t["name"] for t in one["items"]] == ["Job"]
    detail = one["type"]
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


async def test_write_comment_comments_on_a_record() -> None:
    _, server, project = await _setup()
    made = await mcp_call(
        server, "write_record", project_id=project, type_name="Company", values={"name": "G"}
    )
    record_id = made["record"]["id"]
    posted = await mcp_call(server, "write_comment", record_id=record_id, body="Called them")
    assert posted["body"] == "Called them" and posted["editable"] is True
    with pytest.raises(McpToolError) as raised:
        await mcp_call(server, "write_comment", item_id="x", record_id=record_id, body="Both")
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


COMPANY = {
    "name": "Company",
    "purpose": "Companies I may work for",
    "fields": [
        {"name": "name", "kind": "text", "required": True},
        {"name": "tier", "kind": "enum", "options": ["A", "B", "C"]},
    ],
    "key_fields": ["name"],
    "summary_fields": ["name", "tier"],
}
JOB = {
    "name": "Job",
    "purpose": "Openings worth a look",
    "fields": [
        {"name": "title", "kind": "text", "required": True},
        {"name": "company", "kind": "reference", "target_type": "Company", "required": True},
    ],
    "summary_fields": ["title", "company"],
}


async def test_an_agent_designs_linked_record_types_and_fills_them_over_mcp() -> None:
    """Record types could only be defined on the web page or the HTTP route; an agent asked to
    keep structured records could fill types but never make one."""
    svc = await make_service()
    server = await make_server(svc)
    project = str((await svc.create_project("Job hunt")).id)
    made = await mcp_call(server, "create_record_type", project_id=project, definition=COMPANY)
    await mcp_call(server, "create_record_type", project_id=project, definition=JOB)
    acme = await mcp_call(
        server, "write_record", project_id=project, type_name="Company", values={"name": "Acme"}
    )
    job = await mcp_call(
        server,
        "write_record",
        project_id=project,
        type_name="Job",
        values={"title": "Platform engineer", "company": acme["record"]["id"]},
    )
    assert job["created"] is True
    # A field added later; then the type is switched to enforce its rules.
    grown = {**COMPANY, "fields": [*COMPANY["fields"], {"name": "careers_url", "kind": "url"}]}
    changed = await mcp_call(server, "update_record_type", type_id=made["id"], definition=grown)
    assert changed["version"] == 2
    enforced = await mcp_call(server, "update_record_type", type_id=made["id"], mode="enforce")
    assert enforced["mode"] == "enforce"
    described = await mcp_call(server, "list_record_types", project_id=project, type_name="Company")
    assert "careers_url" in {f["name"] for f in described["type"]["fields"]}


async def test_a_breaking_type_edit_over_mcp_needs_confirm_breaking() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project = str((await svc.create_project("Job hunt")).id)
    made = await mcp_call(server, "create_record_type", project_id=project, definition=COMPANY)
    await mcp_call(
        server, "write_record", project_id=project, type_name="Company", values={"name": "Acme"}
    )
    stricter = {
        **COMPANY,
        "fields": [*COMPANY["fields"], {"name": "size", "kind": "number", "required": True}],
    }
    with pytest.raises(McpToolError) as refused:
        await mcp_call(server, "update_record_type", type_id=made["id"], definition=stricter)
    assert refused.value.code == "confirm_required"
    applied = await mcp_call(
        server, "update_record_type", type_id=made["id"], definition=stricter, confirm_breaking=True
    )
    assert applied["version"] == 2


async def test_a_type_another_type_points_at_cannot_be_archived_over_mcp() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project = str((await svc.create_project("Job hunt")).id)
    company = await mcp_call(server, "create_record_type", project_id=project, definition=COMPANY)
    await mcp_call(server, "create_record_type", project_id=project, definition=JOB)
    with pytest.raises(McpToolError) as refused:
        await mcp_call(server, "update_record_type", type_id=company["id"], archived=True)
    assert refused.value.code == "conflict"


async def test_a_read_key_cannot_define_a_record_type() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project = str((await svc.create_project("Job hunt")).id)
    with acting_as(READER), pytest.raises(McpToolError):
        await mcp_call(server, "create_record_type", project_id=project, definition=COMPANY)


async def test_a_definition_with_another_change_is_refused_and_nothing_is_written() -> None:
    """definition sent with archived for a type another type points at: the definition was
    stored, then the archive refused, so the call failed but half of it stayed (CodeRabbit)."""
    svc = await make_service()
    server = await make_server(svc)
    project = str((await svc.create_project("Job hunt")).id)
    company = await mcp_call(server, "create_record_type", project_id=project, definition=COMPANY)
    await mcp_call(server, "create_record_type", project_id=project, definition=JOB)
    grown = {**COMPANY, "fields": [*COMPANY["fields"], {"name": "careers_url", "kind": "url"}]}
    with pytest.raises(McpToolError) as refused:
        await mcp_call(
            server, "update_record_type", type_id=company["id"], definition=grown, archived=True
        )
    assert refused.value.code == "validation"
    described = await mcp_call(server, "list_record_types", project_id=project, type_name="Company")
    assert "careers_url" not in {f["name"] for f in described["type"]["fields"]}
