from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import CredentialValidationError
from notesmcp.sources.github.source import GitHubSource
from tests.providers._context import source_context


def test_github_schema_fields() -> None:
    schema = GitHubSource.CREDENTIAL_SCHEMA
    assert schema.source == "github"
    keys = [f.key for f in schema.fields]
    assert keys == ["token", "login", "owners", "webhook_secret"]
    assert schema.field("token").kind == "secret"
    assert schema.field("owners").kind == "list"
    assert schema.field("webhook_secret").required is False


async def test_github_from_credentials_happy(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await GitHubSource.from_context(
            source_context(
                cache,
                "github",
                Settings(),
                creds={"token": "ghp_x", "login": "octocat", "owners": "a, b , c"},
            )
        )
        assert src.name == "github"
        assert src._parse_owners() == ["a", "b", "c"]
        assert src._token == "ghp_x"
        assert src._settings.github_login == "octocat"
    finally:
        await cache.close()


async def test_github_from_credentials_missing_required(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(CredentialValidationError) as ei:
            await GitHubSource.from_context(
                source_context(
                    cache, "github", Settings(), creds={"token": "x", "login": None, "owners": "a"}
                )
            )
        assert ei.value.field == "login"
    finally:
        await cache.close()
