"""Reproduction for production-deployment-plan P7: the MCP surface loaded into every session."""

from __future__ import annotations

import json
import re
from pathlib import Path

from veloce import TestClient

from notesmcp.config import Settings
from notesmcp.mcp_surface import CORE_TOOLS, ERROR_CODES, MESSAGING_TOOLS, mcp_mount_options

HEADERS = {"X-Requested-With": "NotesMCP", "Accept": "application/json, text/event-stream"}
README = Path(__file__).resolve().parents[2] / "README.md"


def _list_tools(client: TestClient, toolset: str, *, messaging: bool = False) -> list[dict]:
    settings = Settings(mcp_toolset=toolset, mcp_core_messaging=messaging)  # type: ignore[arg-type]
    client.app.mount_mcp(transport="http", path="/mcp", **mcp_mount_options(settings))
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    r = client.post("/mcp", json=body, headers=HEADERS)
    assert r.status_code == 200, r.text
    text = r.text
    if "data:" in text:
        text = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")][-1]
    return json.loads(text)["result"]["tools"]


def _size(tools: list[dict]) -> int:
    return sum(len(json.dumps(t)) for t in tools)


def test_p7_full_toolset_is_still_the_default(client: TestClient) -> None:
    assert Settings().mcp_toolset == "full"
    tools = _list_tools(client, "full")
    assert len(tools) >= 30


def test_p7_core_toolset_is_a_small_curated_subset(client: TestClient) -> None:
    full = _list_tools(client, "full")
    names_full = {t["name"] for t in full}
    assert names_full >= CORE_TOOLS, f"unknown core tools: {CORE_TOOLS - names_full}"
    assert 12 <= len(CORE_TOOLS) <= 26


def test_p7_core_listing_is_much_smaller_than_full(client: TestClient) -> None:
    import asyncio

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    full_size = _size(_list_tools(client, "full"))
    svc = asyncio.run(_build_aggregator())
    core_client = TestClient(create_app(service=svc))
    core_tools = _list_tools(core_client, "core")
    assert {t["name"] for t in core_tools} == CORE_TOOLS
    assert _size(core_tools) < full_size * 0.75  # measured: about two thirds of full


def test_core_publishes_agent_messaging_only_when_asked(client: TestClient) -> None:
    import asyncio

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    names = {t["name"] for t in _list_tools(client, "core", messaging=True)}
    assert names == CORE_TOOLS | MESSAGING_TOOLS and not CORE_TOOLS & MESSAGING_TOOLS
    svc = asyncio.run(_build_aggregator())
    for messaging in (False, True):
        settings = Settings(mcp_toolset="core", mcp_core_messaging=messaging)
        text = str(create_app(service=svc, settings=settings).description)
        assert ("send_message" in text) is messaging and "`find_items`" in text


def test_core_instructions_and_descriptions_name_only_published_tools(
    client: TestClient,
) -> None:
    from notesmcp.agents.mcp_instructions import NOTES_INSTRUCTIONS

    full = {t["name"] for t in _list_tools(client, "full")}
    texts = {"instructions": NOTES_INSTRUCTIONS}
    texts.update({n: d for n, d in _descriptions(client).items() if n in CORE_TOOLS})
    for where, text in texts.items():
        named = {m for m in re.findall(r"`([a-z_]+)", text) if m in full}
        assert named <= CORE_TOOLS, f"{where} names unpublished tools {named - CORE_TOOLS}"


def test_core_has_the_everyday_state_tools() -> None:
    assert {"update_item", "create_link", "get_current_agent"} <= CORE_TOOLS
    assert (
        not {"complete_item", "snooze", "unsnooze", "archive_item", "restore_item", "link_items"}
        & CORE_TOOLS
    )


def _descriptions(client: TestClient) -> dict[str, str]:
    import asyncio

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    core_client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    return {t["name"]: t.get("description", "") for t in _list_tools(core_client, "core")}


def test_p7_search_toolset_publishes_only_the_discovery_tools() -> None:
    import asyncio

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    tools = _list_tools(client, "search")
    assert {t["name"] for t in tools} == {"search_tools", "describe_tools", "run_tools"}
    assert _size(tools) < 6000


def test_p7_compact_lists_trim_bodies_and_say_so(client: TestClient) -> None:
    long_body = "x" * 5000
    client.post("/api/v1/items", json={"title": "big note", "body": long_body}, headers=HEADERS)
    whole = client.get("/api/v1/queries/find-items?compact=false", headers=HEADERS)
    full = whole.json()["items"][0]
    compact = client.get("/api/v1/queries/find-items", headers=HEADERS).json()["items"][0]
    assert len(full["body"]) == 5000 and full["body_truncated"] is False
    assert len(compact["body"]) <= 300 and compact["body_truncated"] is True
    found = client.get("/api/v1/queries/search?q=big&compact=true", headers=HEADERS).json()[
        "items"
    ][0]
    assert found["body_truncated"] is True and "snippet" in found


def test_p7_every_error_code_is_documented() -> None:
    readme = README.read_text(encoding="utf-8")
    missing = [code for code in ERROR_CODES if f"`{code}`" not in readme]
    assert not missing, f"error codes missing from README: {missing}"


def test_p7_error_codes_in_the_table_are_the_ones_the_server_emits(client: TestClient) -> None:
    emitted = set()
    emitted.add(client.get("/api/v1/items/missing").json()["code"])
    emitted.add(
        client.post(
            "/api/v1/items", json={"title": ""}, headers={"X-Requested-With": "NotesMCP"}
        ).json()["code"]
    )
    assert emitted <= set(ERROR_CODES), emitted - set(ERROR_CODES)
    assert all(re.fullmatch(r"[a-z_]+", code) for code in emitted)


def test_p7_every_code_a_gate_answers_with_is_in_the_table() -> None:
    # The gates and sign-in pages build their answers by hand, outside the domain errors.
    src = Path(__file__).resolve().parents[2] / "src" / "notesmcp"
    literal = re.compile(r"error_response\(\s*\"([a-z_]+)\"")
    codes = {
        code for path in src.rglob("*.py") for code in literal.findall(path.read_text("utf-8"))
    }
    assert {"csrf_failed", "session_required"} <= codes
    assert codes - set(ERROR_CODES) == set()
