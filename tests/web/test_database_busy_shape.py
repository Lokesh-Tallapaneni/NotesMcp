"""A database held by another process answers 503 with Retry-After, in the one error shape."""

from __future__ import annotations

from veloce import TestClient, Veloce

from notesmcp.core.errors import DatabaseBusyError
from notesmcp.mcp_surface import ERROR_CODES
from notesmcp.web.errors import register_error_handlers


def test_a_busy_database_is_a_retryable_503() -> None:
    app = Veloce(title="t")
    register_error_handlers(app)

    @app.get("/write")
    async def write() -> dict[str, bool]:
        raise DatabaseBusyError(backend="sqlite", message="The database is busy.")

    refused = TestClient(app).get("/write")
    assert refused.status_code == 503 and refused.headers.get("Retry-After") == "2"
    body = refused.json()
    assert body["code"] == "database_busy" and body["details"]["retry_after"] == 2
    assert ERROR_CODES["database_busy"] == 503
