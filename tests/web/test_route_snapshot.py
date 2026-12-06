"""Every server route is in the reviewed list ``tests/web/api_routes.txt``; runs without node.

Refresh the list with ``UPDATE_API_ROUTES=1 uv run pytest tests/web/test_route_snapshot.py``.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

ROUTE_LIST = Path(__file__).with_name("api_routes.txt")
METHODS = ("get", "post", "put", "patch", "delete")


def _current_routes() -> list[str]:
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    spec = client.get("/openapi.json").json()
    return sorted(
        f"{m.upper()} {path}" for path, item in spec["paths"].items() for m in item if m in METHODS
    )


def test_the_route_list_is_the_reviewed_one() -> None:
    current = _current_routes()
    if os.environ.get("UPDATE_API_ROUTES"):
        ROUTE_LIST.write_text("\n".join(current) + "\n", encoding="utf-8", newline="\n")
    expected = ROUTE_LIST.read_text(encoding="utf-8").splitlines() if ROUTE_LIST.exists() else []
    added = sorted(set(current) - set(expected))
    removed = sorted(set(expected) - set(current))
    assert not added and not removed, (
        "the server's routes changed; update the clients, then refresh the list with "
        f"UPDATE_API_ROUTES=1.\nadded: {added}\nremoved: {removed}"
    )
