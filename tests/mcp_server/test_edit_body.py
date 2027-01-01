"""Agents read a long note by section and change one part of it."""

from __future__ import annotations

import json
from typing import Any

import pytest
from veloce.testclient import AsyncTestClient

from notesmcp.web.app import create_app
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call, mcp_raw

HEADERS = {"X-Requested-With": "NotesMCP"}
BODY = "intro\n\n## Plan\nsteps\n\n## Log\n- one\n"


async def _note(server: Any, body: str = BODY) -> dict[str, Any]:
    made: dict[str, Any] = await mcp_call(server, "create_item", title="N", body=body)
    return made


async def test_an_outline_then_one_section() -> None:
    server = await make_server(await make_service())
    note = await _note(server)
    seen = await mcp_call(server, "get_item", item_id=note["id"], view="outline")
    assert [s["heading"] for s in seen["outline"]] == ["", "Plan", "Log"]
    assert seen["item"]["body"] == "" and seen["item"]["body_truncated"] is True
    part = await mcp_call(server, "get_item", item_id=note["id"], section=["log"])
    assert part["item"]["body"] == "## Log\n- one" and part["item"]["body_truncated"] is True
    full = await mcp_call(server, "get_item", item_id=note["id"])
    assert full["item"]["body"] == BODY and "outline" not in full
    with pytest.raises(McpToolError, match="no heading"):
        await mcp_call(server, "get_item", item_id=note["id"], section=["Nope"])
    with pytest.raises(McpToolError, match="one or the other"):
        await mcp_call(server, "get_item", item_id=note["id"], section=["Log"], view="outline")


async def test_edit_body_changes_one_section_of_the_version_read() -> None:
    svc = await make_service()
    server = await make_server(svc)
    note = await _note(server)
    edit = {"item_id": note["id"], "action": "append", "text": "- [[Nope]]", "section": "Log"}
    with pytest.raises(McpToolError, match="expected_updated_at"):
        await mcp_call(server, "edit_body", **edit)
    done = await mcp_call(server, "edit_body", **edit, expected_updated_at=note["updated_at"])
    assert done["body"] == "## Log\n- one\n- [[Nope]]" and done["body_truncated"] is True
    assert done["warnings"] == ["[[Nope]] is not linked yet: no item has that title"]
    row = await svc.cache.get_item_row(note["id"])
    assert row is not None and row["body"] == BODY + "- [[Nope]]\n"
    with pytest.raises(McpToolError, match="changed since") as stale:
        await mcp_call(server, "edit_body", **edit, expected_updated_at=note["updated_at"])
    assert stale.value.details == {
        "item_id": note["id"],
        "current_updated_at": done["updated_at"],
        "current_section": "## Log\n- one\n- [[Nope]]",
    }
    again = {**edit, "expected_updated_at": stale.value.details["current_updated_at"]}
    assert (await mcp_call(server, "edit_body", **again))["id"] == note["id"]


async def test_a_stale_edit_says_when_its_section_is_gone_and_cuts_a_long_one() -> None:
    server = await make_server(await make_service())
    note = await _note(server)
    await mcp_call(server, "update_item", item_id=note["id"], body="## Plan\n" + "word " * 2000)
    edit = {"item_id": note["id"], "action": "append", "text": "x"}
    edit["expected_updated_at"] = note["updated_at"]
    with pytest.raises(McpToolError) as gone:
        await mcp_call(server, "edit_body", **edit, section="Log")
    assert gone.value.details["current_section"] is None
    with pytest.raises(McpToolError) as long:
        await mcp_call(server, "edit_body", **edit, section="Plan")
    assert len(long.value.details["current_section"]) == 4000
    assert long.value.details["current_section_truncated"] is True


async def test_edit_body_refuses_a_synced_item() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await svc.cache.upsert_item(id="G", source="github", external_id="r#1", title="t", body="b")
    row = await mcp_call(server, "get_item", item_id="G")
    with pytest.raises(McpToolError, match="only local items"):
        await mcp_call(
            server, "edit_body", item_id="G", action="append", text="x",
            expected_updated_at=row["item"]["updated_at"],
        )  # fmt: skip


async def test_an_agents_write_answers_a_preview_of_a_long_body() -> None:
    server = await make_server(await make_service())
    long_body = "word " * 200
    made = await _note(server, long_body)
    assert made["body_truncated"] is True and len(made["body"]) < 300
    edited = await mcp_call(server, "update_item", item_id=made["id"], body=long_body + "x")
    assert edited["body_truncated"] is True


async def test_a_copy_answers_a_preview_to_an_agent_also_on_a_retry() -> None:
    server = await make_server(await make_service())
    made = await _note(server, "word " * 200)
    for _ in range(2):
        copy = await mcp_call(
            server, "duplicate_item", item_id=made["id"], idempotency_key="once"
        )  # fmt: skip
        assert copy["body_truncated"] is True and len(copy["body"]) < 300


async def test_get_item_lists_its_links_short_and_the_waiting_ones() -> None:
    server = await make_server(await make_service())
    target = await _note(server, "")
    source = await mcp_call(server, "create_item", title="S", body="[[N]] [[Later]]")
    links = (await mcp_call(server, "get_item", item_id=source["id"]))["links"]
    assert links == {
        "outgoing": [{"id": target["id"], "title": "N", "link_type": "references"}],
        "outgoing_total": 1,
        "incoming": [],
        "incoming_total": 0,
        "unresolved": ["Later"],
    }
    back = (await mcp_call(server, "get_item", item_id=target["id"]))["links"]
    assert [r["id"] for r in back["incoming"]] == [source["id"]]


def _long_note() -> str:
    """43,868 characters in 60 sections, the size these targets were set for."""
    parts = [f"## Part {n}\n\n" + f"line {n} of the log\n" * 36 + "\n" for n in range(60)]
    text = "".join(parts)
    return text + "x" * (43_868 - len(text)) if len(text) < 43_868 else text[:43_868]


async def test_reading_and_changing_one_part_of_a_long_note_stays_small() -> None:
    svc = await make_service()
    server = await make_server(svc)
    body = _long_note()
    assert len(body) == 43_868
    note = await _note(server, body)
    spent = 0

    async def call(tool: str, **arguments: Any) -> dict[str, Any]:
        nonlocal spent
        raw = await mcp_raw(server, tool, item_id=note["id"], **arguments)
        # A client is billed for one copy: the text, or the same answer as structuredContent.
        spent = len(json.dumps(arguments)) + len(raw["content"][0]["text"])
        return json.loads(raw["content"][0]["text"])

    part = await call("get_item", section=["Part 7"])
    read = spent
    assert part["item"]["body"].startswith("## Part 7") and read < 2_000

    version = part["item"]["updated_at"]
    added = await call(
        "edit_body", action="append", section="Part 7", text="one more", expected_updated_at=version
    )
    assert added["body"].startswith("## Part 7") and added["body"].endswith("one more")
    assert read + spent < 5_000
    new = "new line\n" * 80
    await call(
        "edit_body",
        action="replace",
        section="Part 8",
        text=new,
        expected_updated_at=added["updated_at"],
    )
    assert read + spent < 7_000

    row = await svc.cache.get_item_row(note["id"])
    assert row is not None
    before, after = body.splitlines(), str(row["body"]).splitlines()
    at, end = before.index("## Part 7"), before.index("## Part 9")
    assert after[: at + 1] == before[: at + 1]
    assert after[after.index("## Part 9") :] == before[end:]
    assert after[after.index("## Part 8") - 2] == "one more"


async def test_rest_writes_still_answer_the_whole_body() -> None:
    body = "word " * 200
    async with AsyncTestClient(create_app(service=await make_service())) as http:
        sent = await http.post("/api/v1/items", json={"title": "T", "body": body}, headers=HEADERS)
    made = sent.json()
    assert made["body"] == body and made["body_truncated"] is False
