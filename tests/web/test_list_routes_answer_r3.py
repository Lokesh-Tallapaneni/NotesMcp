"""Every list route answers R3 of claudedocs/api-v2-plan.md: items, next_cursor, limit and total.

Walks the live OpenAPI description, so a list route added later is covered.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web._openapi import fields, resolve
from tests.web.conftest import _build_aggregator

PAGE = {"items", "next_cursor", "limit", "total"}
# One bounded page: the answer has the page fields but takes no cursor.
CAPPED = {
    "/api/v1/saved-views",
    "/api/v1/webhooks/outbound",
    "/api/v1/webhooks/outbound/{webhook_id}/attempts",
    "/api/v1/automations/channels",
    "/api/v1/automations/{automation_id}/runs",
    "/api/v1/projects/{project_id}/people",
    "/api/v1/agents",
    "/api/v1/agents/runtimes",
    "/api/v1/agent-chats",
    "/api/v1/agent-groups",
    "/api/v1/record-types",
    "/api/v1/sources",
    "/api/v1/settings/sources",
    "/api/v1/settings/connected-apps",
}
# A ranked handful of matches for the command palette, and items asked for by id: no pages.
NOT_A_LIST = {"/api/ui/palette", "/api/v1/items"}
# Views made of capped groups; each group says ``truncated`` (R3).
GROUPED = {"/api/v1/queries/agent-context", "/api/v1/queries/review"}


@pytest.fixture(scope="module")
def spec() -> Iterator[dict[str, Any]]:
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    yield client.get("/openapi.json").json()


def _get_routes(spec: dict[str, Any]) -> Iterator[tuple[str, set[str], list[set[str]]]]:
    """Each GET route under /api/v1, its query parameters and the fields of each answer shape."""
    for path, ops in spec["paths"].items():
        get = ops.get("get")
        if not get or not path.startswith("/api/v1/"):
            continue
        params = {p["name"] for p in get.get("parameters", []) if p["in"] == "query"}
        content = get["responses"].get("200", {}).get("content", {})
        schema = content.get("application/json", {}).get("schema")
        if schema is None:
            continue
        shapes = schema.get("oneOf", [schema])
        tops = []
        for shape in shapes:
            resolved = resolve(spec, shape)
            if resolved.get("type") == "object" or "properties" in resolved:
                tops.append(set(fields(spec, resolved)))
        yield path, params, tops


def test_every_list_answer_has_the_page_fields_and_pages_by_cursor(spec: dict[str, Any]) -> None:
    wrong = []
    for path, params, tops in _get_routes(spec):
        for top in tops:
            if "items" not in top or path in NOT_A_LIST:
                continue
            if not top >= PAGE:
                wrong.append(f"{path} answers {sorted(top)}")
            elif path not in CAPPED and not {"limit", "cursor"} <= params:
                wrong.append(f"{path} takes {sorted(params)}")
    assert wrong == []


def test_the_capped_lists_are_still_lists(spec: dict[str, Any]) -> None:
    listed = {path for path, _, tops in _get_routes(spec) if any(top >= PAGE for top in tops)}
    assert listed >= CAPPED


def test_no_route_pages_by_offset_or_says_truncated_outside_a_grouped_view(
    spec: dict[str, Any],
) -> None:
    wrong = []
    for path, params, tops in _get_routes(spec):
        if "offset" in params:
            wrong.append(f"{path} takes offset")
        for top in tops:
            if "next_offset" in top or ("truncated" in top and path not in GROUPED):
                wrong.append(f"{path} answers {sorted(top & {'next_offset', 'truncated'})}")
    assert wrong == []


def test_no_route_answers_a_bare_list(spec: dict[str, Any]) -> None:
    bare = []
    for path, ops in spec["paths"].items():
        get = ops.get("get")
        if not get or not path.startswith(("/api/v1/", "/api/ui/")):
            continue
        content = get["responses"].get("200", {}).get("content", {})
        schema = content.get("application/json", {}).get("schema")
        if schema is not None and resolve(spec, schema).get("type") == "array":
            bare.append(path)
    assert bare == []
