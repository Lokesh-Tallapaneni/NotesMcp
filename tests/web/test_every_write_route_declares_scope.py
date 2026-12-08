"""Every write route declares the key scope it needs, so it is checked before the arguments."""

from __future__ import annotations

from veloce import TestClient

from notesmcp.core.paths import API_PREFIX
from notesmcp.security.scope import declared_scope
from tests.web.conftest import client  # noqa: F401

WRITES = {"POST", "PUT", "PATCH", "DELETE"}

# Settings are gated by SettingsAuthMiddleware (admin key or signed-in session) before any
# route runs; the two preference routes there declare their scope like any other.
_SETTINGS = f"{API_PREFIX}/settings/"


def test_no_write_route_leaves_its_scope_to_the_service(client: TestClient) -> None:  # noqa: F811
    # Undeclared, the service checks the scope only after the body is parsed, so a read key
    # hears "invalid input" (and what the route accepts) instead of "not allowed" (D-B5).
    undeclared = sorted(
        (method, info.path_template or path)
        for method, path, info in client.app.iter_routes(include_hidden=True)
        if method in WRITES
        and (info.path_template or path).startswith(API_PREFIX)
        and not (info.path_template or path).startswith(_SETTINGS)
        and declared_scope(info.dependencies or ()) is None
    )
    assert undeclared == []
