from __future__ import annotations

import pytest

from notesmcp.adapters.postgres.adapter import PostgresAdapter

pytestmark = pytest.mark.asyncio


async def test_postgres_backend_info_shape() -> None:
    """backend_info() parses host/port/database from the DSN without a live connection."""
    a = PostgresAdapter(url="postgresql://user:secret@db.example.com:5433/mydb")
    info = await a.backend_info()
    assert info["backend"] == "postgres"
    assert info["is_remote"] is False
    assert set(info["identity"]).issubset({"host", "port", "database"})
    assert info["identity"]["host"] == "db.example.com"
    assert info["identity"]["port"] == "5433"
    assert info["identity"]["database"] == "mydb"
    assert "secret" not in str(info["identity"])
    assert "password" not in str(info["identity"])


async def test_postgres_backend_info_default_port_omitted() -> None:
    """Port key is absent when the DSN has no explicit port."""
    a = PostgresAdapter(url="postgresql://user:pw@localhost/notes")
    info = await a.backend_info()
    assert info["identity"]["host"] == "localhost"
    assert "database" in info["identity"]
    assert info["identity"]["database"] == "notes"
    assert "port" not in info["identity"]
