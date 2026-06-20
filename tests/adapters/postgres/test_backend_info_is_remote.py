from __future__ import annotations

import pytest

from notesmcp.adapters.postgres.adapter import PostgresAdapter

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("url", "expected_is_remote"),
    [
        ("postgresql://user:pw@localhost/x", False),
        ("postgresql://user:pw@127.0.0.1:5432/x", False),
        ("postgresql://user:pw@[::1]:5432/x", False),
        ("postgresql:///x", False),
        ("postgresql://user:pw@db.host:5432/x", True),
        ("postgresql://user:pw@prod.example.com/x", True),
    ],
)
async def test_postgres_backend_info_is_remote(url: str, expected_is_remote: bool) -> None:
    """is_remote is derived from the URL host: loopback names are local, everything else remote."""
    a = PostgresAdapter(url=url)
    info = await a.backend_info()
    assert info["is_remote"] is expected_is_remote
