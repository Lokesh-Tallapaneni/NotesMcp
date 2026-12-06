"""Every MCP tool publishes an outputSchema, so clients get structured results (MCP-007).

Veloce derives the schema from one response model. The tools below pick their answer with an
``action``/``detail`` argument and return a union of models, which has no single object schema;
giving them one means splitting each into per-answer tools (an API change for agents) or
union support in Veloce. No other tool may join this list.
"""

from __future__ import annotations

from tests.mcp_server._helpers import make_server, make_service

MULTIPLEXERS = frozenset({"sources", "manage_link", "manage_project", "record_types"})


async def test_every_tool_but_the_multiplexers_has_an_output_schema() -> None:
    svc = await make_service()
    try:
        server = await make_server(svc)
        resp = await server.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        )
    finally:
        await svc.cache.close()
    missing = {t["name"] for t in resp["result"]["tools"] if "outputSchema" not in t}
    assert missing == MULTIPLEXERS
