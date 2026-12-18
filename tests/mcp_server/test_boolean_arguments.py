"""A true/false argument is published as a boolean and accepted only as a JSON true or false."""

from __future__ import annotations

import types
import typing
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _is_boolean(annotation: Any) -> bool:
    if typing.get_origin(annotation) is typing.Annotated:
        return _is_boolean(typing.get_args(annotation)[0])
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        inner = [a for a in typing.get_args(annotation) if a is not type(None)]
        return len(inner) == 1 and _is_boolean(inner[0])
    return annotation is bool


async def test_every_boolean_argument_is_published_as_a_boolean() -> None:
    svc = await make_service()
    server = await make_server(svc)
    listing = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    schemas = {t["name"]: t["inputSchema"]["properties"] for t in listing["result"]["tools"]}
    handlers = {
        info.handler.__name__: info.handler
        for _method, _path, info in create_app(service=svc).iter_routes(include_hidden=True)
    }
    wrong: list[str] = []
    checked = 0
    for tool, properties in schemas.items():
        hints = typing.get_type_hints(handlers[tool], include_extras=True)
        for name, prop in properties.items():
            if name in hints and _is_boolean(hints[name]):
                checked += 1
                kinds = {o.get("type") for o in prop.get("anyOf", [prop])}
                if "boolean" not in kinds or not kinds <= {"boolean", "null"}:
                    wrong.append(f"{tool}.{name}: {prop}")
    assert checked >= 12
    assert wrong == []


async def test_update_item_takes_a_json_boolean_and_refuses_a_word() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await mcp_call(server, "create_item", title="Pay rent", is_task=True)
    done = await mcp_call(server, "update_item", item_id=item["id"], done=True)
    assert done["done"] is True
    for value in ("true", 1, "yes"):
        with pytest.raises(McpToolError) as refused:
            await mcp_call(server, "update_item", item_id=item["id"], done=value)
        assert refused.value.code == "validation"
        assert "done" in refused.value.message and "true or false" in refused.value.message


@pytest.mark.parametrize("value", ["true", "yes", 1, 0])
def test_a_rest_body_flag_refuses_anything_but_a_json_boolean(
    client: TestClient,  # noqa: F811
    value: object,
) -> None:
    answer = client.post("/api/v1/items", json={"title": "Buy milk", "is_task": value}, headers=H)
    assert answer.status_code == 422
    body = answer.json()
    assert body["code"] == "validation" and body["details"]["field"] == "is_task"


@pytest.mark.parametrize("value", [True, False, None])
def test_a_rest_body_flag_takes_true_false_and_null(
    client: TestClient,  # noqa: F811
    value: object,
) -> None:
    answer = client.post("/api/v1/items", json={"title": "Buy milk", "is_task": value}, headers=H)
    assert answer.status_code in {200, 201}, answer.text
