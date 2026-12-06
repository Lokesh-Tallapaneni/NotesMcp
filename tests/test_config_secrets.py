"""Secret Settings fields never print, and every reader still gets the value (CORE-012).

A token set in the environment used to appear in ``repr(settings)``, so any log line, error dump
or traceback with locals that showed the settings showed the token.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings, reveal
from notesmcp.sources.github.source import GitHubSource
from notesmcp.sources.todoist.source import TodoistSource
from tests.providers._context import source_context

_TOKEN = "ghp_never_printed_123"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("NOTESMCP_GITHUB_TOKEN", _TOKEN)
    monkeypatch.setenv("NOTESMCP_DROPBOX_REFRESH_TOKEN", "dbx_never_printed")
    return Settings()


_VIEWS: list[Callable[[Settings], str]] = [
    repr,
    str,
    lambda s: str(s.model_dump()),
    lambda s: s.model_dump_json(),
]


@pytest.mark.parametrize("show", _VIEWS)
def test_no_view_of_the_settings_shows_a_secret(
    settings: Settings, show: Callable[[Settings], str]
) -> None:
    text = show(settings)
    assert _TOKEN not in text and "dbx_never_printed" not in text


def test_a_flat_secret_still_configures_its_source(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOTESMCP_GITHUB_TOKEN")
    assert settings.configured_credential("NOTESMCP_GITHUB_TOKEN") == _TOKEN


async def test_saved_credentials_reach_the_clients(settings: Settings) -> None:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    try:
        github = await GitHubSource.from_context(
            source_context(
                cache,
                "github",
                settings,
                creds={"token": "ghp_saved", "login": "me", "owners": "me"},
            )
        )
        todoist = await TodoistSource.from_context(
            source_context(cache, "todoist", settings, creds={"token": "td_saved", "user_id": "1"})
        )
        assert github._token == "ghp_saved"
        assert todoist._client._token == "td_saved"
        assert isinstance(github._settings.github_token, SecretStr)
    finally:
        await cache.close()


def test_reveal_reads_an_unset_secret_as_empty() -> None:
    assert reveal(None) == ""
    assert reveal(SecretStr("x")) == "x"
