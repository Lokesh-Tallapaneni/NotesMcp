"""BaseSource: the shared webhook default, and who overrides it."""

from __future__ import annotations

import pytest

from notesmcp.sources.azure import AzureSource
from notesmcp.sources.base import BaseSource
from notesmcp.sources.blob import BlobSource, DropboxSource, GDriveSource, S3Source
from notesmcp.sources.github import GitHubSource
from notesmcp.sources.local import LocalSource
from notesmcp.sources.notion import NotionSource
from notesmcp.sources.todoist import TodoistSource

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
