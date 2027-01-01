"""Every MCP tool publishes an outputSchema, so clients get structured results (MCP-007).

Veloce derives the schema from the response model. The tools below are deletes: over HTTP they
answer 204 with no body, so there is no result to describe; reading a file may answer a picture.
No other tool may join these lists.
"""

from __future__ import annotations

from tests.mcp_server._helpers import make_server, make_service

NO_BODY = frozenset({"delete_link", "delete_attachment"})
# Answers an image block or text, which no one schema describes.
IMAGE_OR_TEXT = frozenset({"read_attachment"})


async def test_every_tool_but_the_deletes_has_an_output_schema() -> None:
    svc = await make_service()
    try:
        server = await make_server(svc)
        resp = await server.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        )
    finally:
        await svc.cache.close()
    missing = {t["name"] for t in resp["result"]["tools"] if "outputSchema" not in t}
    assert missing == NO_BODY | IMAGE_OR_TEXT
    # One shape per tool: a union would leave a client unable to check what it got (API-013).
    unions = [
        t["name"]
        for t in resp["result"]["tools"]
        if {"anyOf", "oneOf"} & set(t.get("outputSchema", {}))
    ]
    assert not unions
