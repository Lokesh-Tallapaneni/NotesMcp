from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import CredentialValidationError
from notesmcp.sources.todoist.source import TodoistSource
from tests.providers._context import source_context


def test_todoist_schema_fields() -> None:
    schema = TodoistSource.CREDENTIAL_SCHEMA
    assert schema.source == "todoist"
    keys = [f.key for f in schema.fields]
    assert keys == ["token", "user_id"]
    assert schema.field("token").kind == "secret"


async def test_todoist_from_credentials_happy(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await TodoistSource.from_context(
            source_context(cache, "todoist", Settings(), creds={"token": "tdt", "user_id": "123"})
        )
        assert src.name == "todoist"
    finally:
        await cache.close()


async def test_todoist_from_credentials_missing_required(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(CredentialValidationError) as ei:
            await TodoistSource.from_context(
                source_context(
                    cache, "todoist", Settings(), creds={"token": None, "user_id": "123"}
                )
            )
        assert ei.value.field == "token"
    finally:
        await cache.close()
