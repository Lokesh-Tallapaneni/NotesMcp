"""Aggregator surfaces ReadOnlyError when a source omits a write method.

Wave D, finding 4: AzureSource and BlobSource no longer carry stub
``set_body`` / ``mark_done`` etc. that raise NotImplementedError. The
aggregator's ``getattr(source, op, None)`` lookup must produce the same
user-facing ReadOnlyError when the attribute is absent.
"""

from __future__ import annotations

from typing import ClassVar

import pytest
from pydantic import SecretStr

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ReadOnlyError
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SourceStatus, SyncResult
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.blob.source import BlobSource
from tests.providers._context import source_context


class _NoopLocal(BaseSource):
    name = "local"
    is_remote = False

    async def sync(self, *, since, identity):
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=0,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": "local", "identity": {}, "is_remote": False}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=0, exc_class=None)


class FakeBlobStore:
    name = "fake"
    identity: ClassVar[dict[str, str]] = {"file": "test.json"}

    async def open(self) -> None: ...
    async def close(self) -> None: ...

    async def download(self) -> bytes | None:
        return None

    async def size(self) -> int | None:
        return None


@pytest.fixture
async def cache(tmp_path):
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_svc(cache: UnifiedCache, sources: dict[str, object]) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources=sources,  # type: ignore[arg-type]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


def test_azure_source_has_no_set_body_or_mark_undone() -> None:
    """Absence of these methods is the contract finding 4 enforces."""
    assert getattr(AzureSource, "set_body", None) is None
    assert getattr(AzureSource, "mark_undone", None) is None
    # mark_done and set_due remain — Azure does support them.
    assert callable(AzureSource.mark_done)
    assert callable(AzureSource.set_due)


def test_blob_source_has_no_write_methods() -> None:
    for op in ("mark_done", "mark_undone", "set_body", "set_due"):
        assert getattr(BlobSource, op, None) is None, op


@pytest.mark.asyncio
async def test_aggregator_set_body_on_azure_raises_read_only(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projY"
    settings.azure_token = SecretStr("pat")
    src = AzureSource(source_context(cache, "azure", settings))
    svc = _make_svc(cache, {"local": _NoopLocal(), "azure": src})
    await cache.upsert_item(
        id="A1",
        source="azure",
        external_id="42",
        external_url="https://dev.azure.com/orgX/projY/_workitems/edit/42",
        title="azure work item",
        body="original",
        is_task=True,
        done=False,
    )
    with pytest.raises(ReadOnlyError) as ei:
        await svc.set_body("A1", "updated")  # type: ignore[arg-type]
    assert ei.value.source == "azure"


@pytest.mark.asyncio
async def test_aggregator_mark_done_on_blob_raises_read_only(cache: UnifiedCache) -> None:
    src = BlobSource(source_context(cache, "dropbox", Settings()), FakeBlobStore())  # type: ignore[arg-type]
    svc = _make_svc(cache, {"local": _NoopLocal(), "dropbox": src})
    await cache.upsert_item(
        id="B1",
        source="dropbox",
        external_id="abc",
        title="blob row",
        body="",
        is_task=True,
        done=False,
    )
    with pytest.raises(ReadOnlyError) as ei:
        await svc.mark_done("B1")  # type: ignore[arg-type]
    assert ei.value.source == "dropbox"
