"""Remote writes are gated by the provider's declared capabilities, not by probing the source."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ReadOnlyError
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context


class _Local(BaseSource):
    name = "local"
    is_remote = False


class _AzureWithBody(BaseSource):
    """An Azure stand-in that has ``set_body`` although Azure does not declare the capability."""

    name = "azure"
    is_remote = True

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        self.calls.append(body)


@pytest.fixture
async def cache(tmp_path: object) -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _svc(cache: UnifiedCache, sources: dict[str, object]) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources=sources,  # type: ignore[arg-type]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


def _azure(cache: UnifiedCache) -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projY"
    settings.azure_token = SecretStr("pat")
    return AzureSource(source_context(cache, "azure", settings))


async def _seed(cache: UnifiedCache, *, source: str = "azure", done: bool = False) -> None:
    await cache.upsert_item(
        id="A1",
        source=source,
        external_id="42",
        external_url="https://dev.azure.com/orgX/projY/_workitems/edit/42",
        title="work item",
        body="original",
        is_task=True,
        done=done,
    )


async def test_set_body_on_azure_names_the_provider_and_the_action(cache: UnifiedCache) -> None:
    svc = _svc(cache, {"local": _Local(), "azure": _azure(cache)})
    await _seed(cache)
    with pytest.raises(ReadOnlyError) as ei:
        await svc.set_body("A1", "updated")  # type: ignore[arg-type]
    assert ei.value.code == "read_only"
    assert str(ei.value) == "Azure DevOps cannot change the body."
    assert ei.value.details() == {"source": "azure", "item_id": "A1"}


async def test_undo_on_azure_is_refused_cleanly_and_the_item_stays_done(
    cache: UnifiedCache,
) -> None:
    svc = _svc(cache, {"local": _Local(), "azure": _azure(cache)})
    await _seed(cache, done=True)
    with pytest.raises(ReadOnlyError) as ei:
        await svc.mark_undone("A1")  # type: ignore[arg-type]
    assert str(ei.value) == "Azure DevOps cannot reopen a done item."
    row = await cache.get_item_row("A1")
    assert row is not None and bool(row["done"])


async def test_the_registry_wins_over_a_method_the_source_happens_to_have(
    cache: UnifiedCache,
) -> None:
    azure = _AzureWithBody()
    svc = _svc(cache, {"local": _Local(), "azure": azure})
    await _seed(cache)
    with pytest.raises(ReadOnlyError, match="Azure DevOps cannot change the body"):
        await svc.set_body("A1", "updated")  # type: ignore[arg-type]
    assert azure.calls == []


async def test_a_provider_only_write_on_a_local_item_names_providers_by_title(
    cache: UnifiedCache,
) -> None:
    svc = _svc(cache, {"local": _Local()})
    await _seed(cache, source="local")
    with pytest.raises(ReadOnlyError) as ei:
        await svc.set_remote_status("A1", "closed")  # type: ignore[arg-type]
    assert "(GitHub, Notion, Azure DevOps, Todoist)" in str(ei.value)
    assert "local item" in str(ei.value)
