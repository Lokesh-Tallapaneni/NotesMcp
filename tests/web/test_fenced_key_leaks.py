"""A key fenced to project A learns nothing about project B, over REST and over MCP.

Walks the live OpenAPI description (as ``test_every_write_route_validates.py`` does), so a route
added later is covered without editing this file: every read is called with A's ids and must not
answer with a B id, title, tag, person or project name; called with B's ids it must answer exactly
as for an id that does not exist.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce.contrib.mcp.server import MCPServer

from notesmcp.core.ulid import new_ulid
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import acting_as
from tests._sign_in_kinds import KINDS, SignInKind, key_of, sign_in_token
from tests.mcp_server._helpers import mcp_raw
from tests.web._fence_seed import FenceSeed, H, build_seed, fill

# Routes the walk leaves out, each with the reason.
SKIP: dict[str, str] = {
    "/api/v1/events": "a stream; test_live_events_outside_the_fence_are_dropped covers it",
    "/api/v1/export": "refused for a fenced key; test_export_refused_for_fenced_key covers it",
    "/api/v1/media": "fetches a remote URL; holds no item data",
    "/api/v1/sources/{name}/attachment/{attachment_id}": "a provider's file; no provider here",
}
# Agent messaging is a deliberate channel outside the fence (owner's decision, 2026-12-09).
SKIP_PREFIXES = ("/api/v1/agents/",)
# A word in both projects, so a search has B hits to leave out (a marker would be echoed back).
QUERY_VALUES = {"q": "task", "query": "task", "text": "task", "question": "task"}


@pytest.fixture
def seed(tmp_path: Path) -> Iterator[FenceSeed]:
    # Per test, so the suite's cleanup closes its cache: an open aiosqlite thread hangs pytest.
    yield build_seed(tmp_path)


def _reads(seed: FenceSeed) -> list[tuple[str, dict[str, Any]]]:
    spec = seed.owner.get("/openapi.json").json()
    reads = []
    for path, ops in sorted(spec["paths"].items()):
        if not path.startswith("/api/") or path in SKIP or path.startswith(SKIP_PREFIXES):
            continue
        if "get" in ops:
            reads.append((path, ops["get"]))
    return reads


def _query(op: dict[str, Any], ids: dict[str, str]) -> dict[str, str]:
    args = {}
    for p in op.get("parameters", []):
        if p.get("in") != "query":
            continue
        name = p["name"]
        if name in ids:
            args[name] = ids[name]
        elif name in QUERY_VALUES:
            args[name] = QUERY_VALUES[name]
        elif p.get("required"):
            args[name] = "1"
    return args


def test_every_read_route_leaks_nothing(seed: FenceSeed) -> None:
    leaks, errors = [], []
    for path, op in _reads(seed):
        url = fill(path, seed.a.ids)
        if url is None:
            continue
        r = seed.fenced.get(url, params=_query(op, seed.a.ids))
        if r.status_code >= 500:
            errors.append(f"{path}: {r.status_code}")
        found = seed.leaks(r.text)
        if found:
            leaks.append(f"{path}: {found}")
    assert not errors, errors
    assert not leaks, "\n".join(leaks)


def test_foreign_ids_look_missing(seed: FenceSeed) -> None:
    wrong = []
    for path, op in _reads(seed):
        if "{" not in path:
            continue
        url_b = fill(path, seed.b.ids)
        if url_b is None:
            continue
        unknown = {k: new_ulid() if len(v) > 8 else v for k, v in seed.b.ids.items()}
        url_x = fill(path, unknown)
        assert url_x is not None
        rb = seed.fenced.get(url_b, params=_query(op, seed.b.ids))
        rx = seed.fenced.get(url_x, params=_query(op, unknown))
        body_b = rb.text
        for k, v in seed.b.ids.items():
            body_b = body_b.replace(v, unknown[k])
        if rb.status_code != rx.status_code or body_b != rx.text:
            wrong.append(f"{path}: B {rb.status_code} {rb.text[:120]} vs unknown {rx.status_code}")
    assert not wrong, "\n".join(wrong)


def test_reads_that_take_an_id_in_the_query_hide_the_other_project(seed: FenceSeed) -> None:
    # One id at a time: these refuse both together, so the walk above only sees their 422.
    for path, name in (
        ("comments", "item_id"),
        ("comments", "record_id"),
        ("queries/gather", "item_id"),
    ):
        mine, theirs = (
            seed.fenced.get(f"/api/v1/{path}", params={name: side.ids[name]})
            for side in (seed.a, seed.b)
        )
        assert (mine.status_code, theirs.status_code) == (200, 404), (path, name, mine.text)
        assert not seed.leaks(mine.text), (path, name)
    found = seed.fenced.get("/api/v1/queries/gather", params={"question": "task"})
    assert found.json()["passages"] and not seed.leaks(found.text)


def _total(seed: FenceSeed, url: str, **params: str) -> Any:
    r = seed.fenced.get(url, params=params)
    assert r.status_code == 200, (url, r.text)
    return r.json()


def test_counts_equal_fence_totals(seed: FenceSeed) -> None:
    # A holds two tasks (one in sub-project Web) and one note; B and the Inbox add more.
    found = _total(seed, "/api/v1/queries/find-items", limit="100")
    assert {i["title"] for i in found["items"]} == {"Alpha task", "Alpha note", "web child task"}
    tasks = _total(seed, "/api/ui/tasks/view")
    assert tasks.get("total", len(tasks.get("items", []))) == 2
    projects = _total(seed, "/api/v1/projects")
    names = {p["name"] for p in projects.get("items", projects)}
    assert names == {"Alpha", "Web"}


def test_neighbours_outside_fence_are_left_out(seed: FenceSeed) -> None:
    rel = _total(seed, f"/api/v1/items/{seed.a.ids['item_id']}")["relationships"]
    assert seed.b.ids["item_id"] not in json.dumps(rel)
    links = _total(seed, f"/api/v1/items/{seed.a.ids['to_item_id']}/links")
    assert seed.b.ids["to_item_id"] not in json.dumps(links)


def test_writes_into_b_are_not_found(seed: FenceSeed) -> None:
    b = seed.b.ids
    c = seed.fenced
    tries = [
        c.patch(f"/api/v1/items/{b['item_id']}", json={"title": "x"}, headers=H),
        c.patch(f"/api/v1/items/{b['item_id']}", json={"done": True}, headers=H),
        c.post("/api/v1/items", json={"title": "x", "project_id": b["project_id"]}, headers=H),
        c.post(
            "/api/v1/records",
            json={
                "project_id": b["project_id"],
                "type_name": b["type_name"],
                "values": {"title": "x"},
            },
            headers=H,
        ),
        c.post(
            "/api/v1/records",
            json={
                "project_id": b["project_id"],
                "type_name": b["type_name"],
                "record_id": b["record_id"],
                "archived": True,
            },
            headers=H,
        ),
        c.delete(f"/api/v1/records/{b['record_id']}", headers=H),
        c.post(
            "/api/v1/links",
            json={
                "from_item_id": b["item_id"],
                "to_item_id": seed.a.ids["item_id"],
                "link_type": "blocks",
            },
            headers=H,
        ),
        c.post(
            "/api/v1/links",
            json={"from_item_id": seed.a.ids["item_id"], "to_item_id": b["item_id"]},
            headers=H,
        ),
        c.patch(
            f"/api/v1/items/{seed.a.ids['item_id']}",
            json={"project_id": b["project_id"]},
            headers=H,
        ),
        c.patch(f"/api/v1/projects/{b['project_id']}", json={"name": "x"}, headers=H),
    ]
    assert [(r.status_code, r.json().get("code")) for r in tries] == [(404, "not_found")] * len(
        tries
    )
    after = seed.owner.get(f"/api/v1/items/{b['item_id']}", headers=H).json()["item"]
    assert (after["title"], after["done"]) == ("BRAVO task", False)


def test_export_refused_for_fenced_key(seed: FenceSeed) -> None:
    r = seed.fenced.get("/api/v1/export")
    assert (r.status_code, r.json()["code"]) == (404, "not_found")


def test_create_without_project_lands_in_the_fence(seed: FenceSeed) -> None:
    r = seed.fenced.post("/api/v1/items", json={"title": "fenced idea"}, headers=H)
    assert r.status_code == 201, r.text
    assert r.json()["project_id"] == seed.a.ids["project_id"]


async def _tools(seed: FenceSeed) -> tuple[MCPServer, list[dict[str, Any]]]:
    from tests.mcp_server.test_stdio_identity import _initialized

    server = await _initialized(MCPServer(seed.fenced.app))
    listed = await server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    return server, list(listed["result"]["tools"])  # type: ignore[index]


@pytest.mark.parametrize("kind", KINDS)
async def test_mcp_tools_leak_nothing(seed: FenceSeed, kind: SignInKind) -> None:
    fence = [(seed.a.ids["project_id"], "write")]
    key = await key_of(seed.svc.cache, await sign_in_token(seed.svc.cache, kind, projects=fence))
    leaks = []
    with acting_as(await ak.key_actor(seed.svc.cache, key)):
        server, tools = await _tools(seed)
        for tool in tools:
            if (
                tool["name"].startswith("agents_")
                or tool.get("annotations", {}).get("readOnlyHint") is not True
            ):
                continue
            props = tool.get("inputSchema", {}).get("properties", {})
            required = tool.get("inputSchema", {}).get("required", [])
            args = {n: seed.a.ids[n] for n in props if n in seed.a.ids}
            args.update({n: QUERY_VALUES[n] for n in props if n in QUERY_VALUES})
            if any(n not in args for n in required):
                continue
            answer = await mcp_raw(server, tool["name"], **args)
            found = seed.leaks(json.dumps(answer, default=str))
            if found:
                leaks.append(f"{tool['name']}: {found}")
    assert not leaks, "\n".join(leaks)
