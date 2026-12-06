"""The API's parameters, body and response fields, and the MCP tool names, are the reviewed ones.

``test_route_snapshot`` catches a removed path; this catches a renamed or removed parameter, a
parameter that became required, a removed response field and a renamed MCP tool (tool names
come from handler names, so renaming a function renames the tool). The Android app and agents
read these. After updating the clients, refresh with
``UPDATE_API_CONTRACT=1 uv run pytest tests/web/test_api_contract_snapshot.py``.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from veloce import TestClient

from notesmcp.web.app import create_app
from tests.mcp_server._helpers import list_tool_names, make_server, make_service
from tests.web._openapi import fields, resolve
from tests.web.conftest import _build_aggregator

CONTRACT = Path(__file__).with_name("api_contract.json")
METHODS = ("get", "post", "put", "patch", "delete")


def _body_fields(spec: dict[str, Any], op: dict[str, Any]) -> list[str]:
    content = op.get("requestBody", {}).get("content", {}).get("application/json", {})
    schema = resolve(spec, content.get("schema", {}))
    required = set(schema.get("required", []))
    return sorted(f"{n}{'*' if n in required else ''}" for n in fields(spec, schema))


def _response_fields(spec: dict[str, Any], op: dict[str, Any]) -> list[str]:
    content = op.get("responses", {}).get("200", {}).get("content", {})
    schema = content.get("application/json", {}).get("schema", {})
    return sorted(fields(spec, schema))


def _current_contract() -> dict[str, Any]:
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    spec = client.get("/openapi.json").json()
    routes: dict[str, Any] = {}
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if method not in METHODS:
                continue
            routes[f"{method.upper()} {path}"] = {
                "params": sorted(
                    f"{p['in']}:{p['name']}{'*' if p.get('required') else ''}"
                    for p in op.get("parameters", [])
                ),
                "body": _body_fields(spec, op),
                "response": _response_fields(spec, op),
            }

    async def tools() -> list[str]:
        svc = await make_service()
        try:
            return sorted(await list_tool_names(await make_server(svc)))
        finally:
            await svc.cache.close()

    return {"routes": dict(sorted(routes.items())), "mcp_tools": asyncio.run(tools())}


def _differences(expected: dict[str, Any], current: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for name in sorted(set(expected["mcp_tools"]) ^ set(current["mcp_tools"])):
        was = "removed" if name in expected["mcp_tools"] else "added"
        found.append(f"mcp tool {was}: {name}")
    for route in sorted(set(expected["routes"]) | set(current["routes"])):
        before, after = expected["routes"].get(route), current["routes"].get(route)
        if before is None or after is None:
            continue  # a whole route added or removed is test_route_snapshot's report
        for part in ("params", "body", "response"):
            for entry in sorted(set(before[part]) ^ set(after[part])):
                was = "removed" if entry in before[part] else "added"
                found.append(f"{route} {part} {was}: {entry}")
    return found


def test_the_api_contract_is_the_reviewed_one() -> None:
    current = _current_contract()
    if os.environ.get("UPDATE_API_CONTRACT"):
        CONTRACT.write_text(json.dumps(current, indent=1) + "\n", encoding="utf-8", newline="\n")
    expected = json.loads(CONTRACT.read_text(encoding="utf-8"))
    changed = _differences(expected, current)
    assert not changed, (
        "the API contract changed; update the Android app and agents, then refresh with "
        "UPDATE_API_CONTRACT=1.\n" + "\n".join(changed)
    )
