"""Routes live in web/pages (HTML) or web/api (JSON) and the API prefix is declared once."""

from __future__ import annotations

import ast
import asyncio
import pkgutil
import re
from pathlib import Path

import pytest
from veloce import TestClient

import notesmcp.web.api as api_pkg
from notesmcp.web.api import API_PREFIX, DOMAINS, UI_PREFIX
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

WEB = Path(api_pkg.__file__).resolve().parent.parent
# Mounted separately from DOMAINS: outside the API prefix or only for aggregator deployments.
SEPARATELY_MOUNTED = {"webhooks", "agents_ws", "settings"}


def _route_paths(path: Path) -> list[str]:
    paths: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for dec in node.decorator_list:
            is_route = (
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and isinstance(dec.func.value, ast.Name)
                and dec.func.value.id == "router"
                and dec.args
                and isinstance(dec.args[0], ast.Constant)
                and isinstance(dec.args[0].value, str)
            )
            if is_route:
                paths.append(dec.args[0].value)  # type: ignore[union-attr]
    return paths


def test_no_route_repeats_the_api_prefix() -> None:
    offenders = {
        f.name: [p for p in _route_paths(f) if p.startswith(API_PREFIX)]
        for f in (WEB / "api").rglob("*.py")
    }
    assert {k: v for k, v in offenders.items() if v} == {}


def test_pages_declare_no_api_routes() -> None:
    offenders = {
        f.name: [p for p in _route_paths(f) if p.startswith(API_PREFIX)]
        for f in (WEB / "pages").rglob("*.py")
    }
    assert {k: v for k, v in offenders.items() if v} == {}


def test_every_api_module_with_routes_is_mounted() -> None:
    mounted = {m.__name__.rsplit(".", 1)[-1] for m in DOMAINS} | SEPARATELY_MOUNTED
    with_routes = {
        m.name
        for m in pkgutil.iter_modules(api_pkg.__path__)
        if _route_paths(WEB / "api" / f"{m.name}.py")
    }
    assert with_routes - mounted == set()


def test_no_module_is_named_after_a_page_version() -> None:
    names = {p.name for p in WEB.rglob("*.py")}
    assert not any(name.startswith("v3") or "_v3" in name for name in names)


def test_the_scanner_catches_a_prefixed_route(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text('@router.get("/api/v1/x")\nasync def x(): ...\n', encoding="utf-8")
    assert _route_paths(bad) == ["/api/v1/x"]


# The path scheme in the ``notesmcp.web.api`` docstring. A new root is a new domain: add it here
# only when it is a plural noun that owns its routes, not a verb or a second home for an old one.
API_ROOTS = {
    "agent-chats", "agent-groups", "agent-rules", "agent-runs", "agents", "api-keys", "archive",
    "attachments",
    "automations", "changes", "comments", "events", "export", "health", "items",
    "links", "media", "messages", "projects", "queries", "record-history",
    "record-types", "records", "saved-views", "settings", "sources", "tags", "webhooks",
}  # fmt: skip
UI_ROOTS = {
    "agent-chats", "agent-groups", "agent-runs", "agents", "automations", "dates", "graph",
    "items", "map", "nav", "palette", "projects", "record-search", "record-types", "records",
    "tasks", "today", "tree",
}  # fmt: skip
# Names from before the verb_noun rule. Each is an MCP tool or a stored key action, so renaming
# one needs a migration of api_key_limits.actions; they leave as their routes are consolidated.
FROZEN_HANDLER_NAMES = {
    "api_close_the_day", "api_cmdk", "api_connected_keys", "api_events", "api_graph_view",
    "api_item_view", "api_map_clusters", "api_map_view", "api_nav_about",
    "api_nav_counts", "api_project_view", "api_sync_rules",
    "api_tasks_by_project", "api_tasks_view", "api_today_view", "api_tree_level",
}  # fmt: skip
_KEBAB = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "websocket"}


@pytest.fixture(scope="module")
def served_paths() -> list[str]:
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    return list(client.get("/openapi.json").json()["paths"])


def _handler_names() -> list[str]:
    names = []
    for path in (WEB / "api").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if any(
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and isinstance(dec.func.value, ast.Name)
                and dec.func.value.id.endswith("router")
                and dec.func.attr in _ROUTE_METHODS
                for dec in node.decorator_list
            ):
                names.append(node.name)
    return names


def _roots(paths: list[str], prefix: str) -> set[str]:
    return {p.removeprefix(prefix + "/").split("/")[0] for p in paths if p.startswith(prefix + "/")}


def test_every_path_segment_is_lowercase_kebab(served_paths: list[str]) -> None:
    offenders = [
        path
        for path in served_paths
        for segment in path.strip("/").split("/")
        if segment and not segment.startswith("{") and not _KEBAB.fullmatch(segment)
    ]
    assert offenders == []


def test_api_roots_are_the_known_domains(served_paths: list[str]) -> None:
    assert _roots(served_paths, API_PREFIX) == API_ROOTS


def test_page_read_model_roots_are_the_known_pages(served_paths: list[str]) -> None:
    assert _roots(served_paths, UI_PREFIX) == UI_ROOTS


def test_many_item_actions_sit_under_their_collection(served_paths: list[str]) -> None:
    assert f"{API_PREFIX}/items/bulk" in served_paths
    assert f"{API_PREFIX}/records/bulk" in served_paths
    assert not [p for p in served_paths if p.rstrip("/").endswith("/apply")]


def test_new_handlers_are_verb_noun() -> None:
    names = _handler_names()
    unfrozen = [n for n in names if (n.startswith("api_") or "_" not in n)]
    assert sorted(set(unfrozen) - FROZEN_HANDLER_NAMES) == []
    # A renamed or removed legacy handler leaves the frozen list with it.
    assert FROZEN_HANDLER_NAMES - set(names) == set()


def test_the_agents_domain_has_one_root_per_resource(served_paths: list[str]) -> None:
    agents = {p for p in served_paths if p.startswith(f"{API_PREFIX}/agent")}
    assert {p.split("/")[3] for p in agents} == {
        "agents",
        "agent-chats",
        "agent-groups",
        "agent-rules",
        "agent-runs",
    }
    # Managed agents and the agent-to-agent inbox are different resources with different roots.
    assert f"{API_PREFIX}/agents/{{agent_id}}/conversations" in served_paths
    assert f"{API_PREFIX}/messages/peers" in served_paths
