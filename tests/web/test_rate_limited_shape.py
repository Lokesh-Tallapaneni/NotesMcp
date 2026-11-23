"""A rate-limited call answers in the one error shape, over REST and over MCP."""

from __future__ import annotations

from veloce import TestClient, Veloce
from veloce.middleware import RateLimitMiddleware

from notesmcp.mcp_surface import ERROR_CODES
from notesmcp.web.errors import register_error_handlers


def _app() -> Veloce:
    app = Veloce(title="t")
    app.add_middleware(RateLimitMiddleware, max_requests=1, window_seconds=60)
    register_error_handlers(app)

    @app.get("/ping", expose_as_mcp_tool=True, mcp_description="Ping.")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    return app


def test_rest_429_is_the_error_shape() -> None:
    client = TestClient(_app())
    assert client.get("/ping").status_code == 200
    refused = client.get("/ping")
    assert refused.status_code == 429 and refused.headers.get("Retry-After")
    body = refused.json()
    assert body["code"] == "rate_limited" and body["details"]["retry_after"] > 0
    assert ERROR_CODES["rate_limited"] == 429


def test_mcp_over_http_429_is_the_error_shape() -> None:
    # The limiter counts HTTP requests, so over MCP the refusal is the /mcp response itself.
    app = _app()
    app.mount_mcp(transport="http", path="/mcp")
    client = TestClient(app)
    headers = {"Accept": "application/json, text/event-stream"}
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    assert client.post("/mcp", json=call, headers=headers).status_code == 200
    refused = client.post("/mcp", json=call, headers=headers)
    assert refused.status_code == 429
    assert refused.json()["code"] == "rate_limited"
