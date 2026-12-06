"""BaseSource: the shared webhook default, and who overrides it."""

from __future__ import annotations

import pytest

from notesmcp.providers.base import BaseSource
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.blob.source import BlobSource, DropboxSource, GDriveSource, S3Source
from notesmcp.sources.github.source import GitHubSource
from notesmcp.sources.local.source import LocalSource
from notesmcp.sources.notion.source import NotionSource
from notesmcp.sources.todoist.source import TodoistSource

NO_WEBHOOK = [LocalSource, BlobSource, DropboxSource, S3Source, GDriveSource]
NOT_YET = [AzureSource, NotionSource, TodoistSource]


@pytest.mark.parametrize("cls", [*NO_WEBHOOK, *NOT_YET, GitHubSource])
def test_every_source_is_a_base_source(cls: type) -> None:
    assert issubclass(cls, BaseSource)


@pytest.mark.parametrize("cls", [*NO_WEBHOOK, *NOT_YET])
def test_sources_without_a_webhook_inherit_the_default(cls: type) -> None:
    assert cls.handle_webhook is BaseSource.handle_webhook  # type: ignore[attr-defined]


def test_github_keeps_its_own_webhook_handler() -> None:
    assert GitHubSource.handle_webhook is not BaseSource.handle_webhook


class _Named(BaseSource):
    name = "demo"


async def test_default_webhook_rejects_without_raising() -> None:
    result = await _Named().handle_webhook(headers={}, body=b"{}", secret="s")
    assert result == {
        "accepted": False,
        "triggered_sync": False,
        "changed_item_ids": [],
        "detail": "demo source has no webhook",
    }


@pytest.mark.parametrize("secret", [None, "", "shh"])
async def test_default_webhook_ignores_secret_and_body(secret: str | None) -> None:
    result = await _Named().handle_webhook(headers={"x": "y"}, body=b"\x00\xff", secret=secret)
    assert result["accepted"] is False and result["triggered_sync"] is False


class _WithIdentity(BaseSource):
    name = "demo"

    def __init__(self, identity: str) -> None:
        self._me = identity

    @property
    def identity(self) -> str:
        return self._me


@pytest.mark.parametrize(
    ("me", "value", "expected"),
    [
        ("octocat", "octocat", True),
        ("octocat", "OctoCat", True),
        ("octocat", "alice", False),
        ("", "", False),
        ("octocat", "", False),
        ("octocat", " Octocat ", True),
    ],
)
def test_default_identity_match_ignores_case(me: str, value: str, expected: bool) -> None:
    assert _WithIdentity(me).identity_matches(value) is expected


async def test_default_close_does_nothing() -> None:
    assert await _Named().close() is None


HOOKS = ("identity_matches", "note_sync_failure", "restore_sync_state", "close")


@pytest.mark.parametrize("hook", HOOKS)
def test_the_source_protocol_declares_every_hook(hook: str) -> None:
    from notesmcp.aggregator._stub import UnconfiguredSource
    from notesmcp.providers.contract import SourceProvider

    assert hook in vars(SourceProvider)
    assert callable(getattr(BaseSource, hook))
    assert callable(getattr(UnconfiguredSource, hook))
