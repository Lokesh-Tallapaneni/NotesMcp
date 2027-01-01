"""Comments on records, deleting and restoring comments, project updates and item attachments
over MCP: each was on the web page and the HTTP API only."""

from __future__ import annotations

import base64

import pytest

from notesmcp.services import attachments, record_types
from tests.mcp_server._helpers import (
    McpToolError,
    add_item_via_service,
    list_tool_names,
    make_server,
    make_service,
    mcp_call,
)
from tests.records_shapes import job_types

pytestmark = pytest.mark.asyncio

NEW_TOOLS = {
    "list_comments",
    "list_project_updates",
    "post_project_update",
    "list_item_attachments",
    "delete_attachment",
}


async def test_the_new_tools_are_listed() -> None:
    names = await list_tool_names(await make_server(await make_service()))
    assert names >= NEW_TOOLS
    assert not names & {
        "list_record_comments",
        "delete_comment",
        "restore_comment",
        "list_updates",
        "post_update",
    }


async def _record(svc: object) -> tuple[str, str]:
    project = str((await svc.create_project("Jobs")).id)  # type: ignore[attr-defined]
    await record_types.define_type(svc, project, job_types()["Company"], author="tester")  # type: ignore[arg-type]
    return project, "Company"


async def test_a_record_thread_is_read_edited_deleted_and_restored_over_mcp() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project, type_name = await _record(svc)
    made = await mcp_call(
        server, "write_record", project_id=project, type_name=type_name, values={"name": "Acme"}
    )
    record_id = made["record"]["id"]
    posted = await mcp_call(server, "write_comment", record_id=record_id, body="first call")
    edited = await mcp_call(
        server, "write_comment", record_id=record_id, comment_id=posted["id"], body="second call"
    )
    assert edited["body"] == "second call" and edited["edited"] is True
    thread = await mcp_call(server, "list_comments", record_id=record_id)
    assert [c["body"] for c in thread["items"]] == ["second call"]
    gone = await mcp_call(
        server, "write_comment", record_id=record_id, comment_id=posted["id"], deleted=True
    )
    assert gone["deleted"] is True
    assert (await mcp_call(server, "list_comments", record_id=record_id))["items"] == []
    back = await mcp_call(
        server, "write_comment", record_id=record_id, comment_id=posted["id"], deleted=False
    )
    assert "deleted" not in back and back["body"] == "second call"
    thread = await mcp_call(server, "list_comments", record_id=record_id)
    assert [c["id"] for c in thread["items"]] == [posted["id"]]


async def test_an_item_comment_is_deleted_and_restored_over_mcp() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="kept here")
    posted = await mcp_call(server, "write_comment", item_id=item["id"], body="note")
    await mcp_call(
        server, "write_comment", item_id=item["id"], comment_id=posted["id"], deleted=True
    )
    assert (await mcp_call(server, "list_comments", item_id=item["id"]))["items"] == []
    await mcp_call(
        server, "write_comment", item_id=item["id"], comment_id=posted["id"], deleted=False
    )
    thread = await mcp_call(server, "list_comments", item_id=item["id"])
    assert [c["body"] for c in thread["items"]] == ["note"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"deleted": True},  # no comment_id
        {"deleted": True, "comment_id": "c", "body": "x"},  # a body with a delete
        {"comment_id": "c"},  # an edit without a body
        {},  # a new comment without a body
    ],
    ids=["delete-without-comment", "delete-with-body", "edit-without-body", "new-without-body"],
)
async def test_write_comment_refuses_a_muddled_call(arguments: dict[str, object]) -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="kept here")
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "write_comment", item_id=item["id"], **arguments)
    assert err.value.code == "validation"


async def test_project_updates_are_posted_and_listed_over_mcp() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project = str((await svc.create_project("Launch")).id)
    first = await mcp_call(
        server, "post_project_update", project_id=project, body="Kickoff done", health="on_track"
    )
    await mcp_call(server, "post_project_update", project_id=project, body="Vendor late")
    listed = await mcp_call(server, "list_project_updates", project_id=project)
    assert [u["body"] for u in listed["items"]] == ["Vendor late", "Kickoff done"]
    assert listed["items"][1]["id"] == first["id"]


async def test_item_attachments_are_listed_and_deleted_over_mcp(tmp_path: object) -> None:
    svc = await make_service()
    svc.settings.attachments_path = tmp_path  # type: ignore[assignment]
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="with a file")
    stored = await attachments.store(
        svc,
        item["id"],
        file_name="plan.txt",
        content_base64=base64.b64encode(b"the plan").decode(),
        added_by="tester",
    )
    listed = await mcp_call(server, "list_item_attachments", item_id=item["id"])
    assert [a["file_name"] for a in listed["items"]] == ["plan.txt"]
    await mcp_call(server, "delete_attachment", attachment_id=stored["id"])
    assert (await mcp_call(server, "list_item_attachments", item_id=item["id"]))["items"] == []


async def test_a_key_granted_write_comment_alone_cannot_delete_a_comment() -> None:
    from notesmcp.security.scope import Actor, acting_as

    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="kept here")
    posted = await mcp_call(server, "write_comment", item_id=item["id"], body="note")
    limited = Actor(
        prefix="nmk_limited", label="limited", scope="write", actions=("write_comment",)
    )
    with acting_as(limited), pytest.raises(McpToolError) as err:
        await mcp_call(
            server, "write_comment", item_id=item["id"], comment_id=posted["id"], deleted=True
        )
    assert err.value.code == "action_not_allowed"


async def test_an_agent_admin_key_cannot_change_someone_elses_comment() -> None:
    """Any admin scope passed the author check, so an agent's admin key could edit, delete or
    restore your comments; that exception is the owner's (CodeRabbit on #243)."""
    from notesmcp.security.scope import Actor, acting_as

    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="kept here")
    yours = await mcp_call(server, "write_comment", item_id=item["id"], body="mine")
    agent = Actor(prefix="nmk_agentadmin", label="bot", scope="admin", kind="agent")
    with acting_as(agent), pytest.raises(McpToolError) as err:
        await mcp_call(
            server, "write_comment", item_id=item["id"], comment_id=yours["id"], deleted=True
        )
    assert err.value.code == "not_comment_author"
    person = Actor(prefix="nmk_phone", label="phone", scope="admin", kind="person")
    with acting_as(person):
        await mcp_call(
            server, "write_comment", item_id=item["id"], comment_id=yours["id"], deleted=True
        )
