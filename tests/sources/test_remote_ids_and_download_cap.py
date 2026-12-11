"""Ids that go into a URL are checked first, and a downloaded attachment has a size cap."""

from __future__ import annotations

from typing import Any

import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, ConfigError, ValidationError
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.blob.gdrive_store import GoogleDriveStore
from notesmcp.sources.blob.s3_store import S3Store
from tests.databases import make_cache
from tests.providers._context import source_context

_GUID = "6da27946-97d6-4b7a-93bf-2dfb086425a5"
_API = "https://dev.azure.com/o/p/_apis"
_CAP = 25 * 1024 * 1024


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _azure(cache: UnifiedCache) -> AzureSource:
    settings = Settings(azure_org="o", azure_project="p", azure_token="t", azure_upn="me@x")
    src = AzureSource(source_context(cache, "azure", settings))
    await src._client.connect()
    src._opened = True
    return src


@pytest.mark.parametrize(
    "bad", ["../wiql", "x?api-version=1", _GUID + "/../../wiql", "", "not-a-guid", _GUID + "#"]
)
async def test_azure_attachment_ids_must_be_guids(cache: UnifiedCache, bad: str) -> None:
    src = await _azure(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        route = mock.route()
        with pytest.raises(ValidationError):
            await src.fetch_attachment(bad)
        assert not route.called
    await src.close()


async def test_an_azure_attachment_within_the_cap_downloads(cache: UnifiedCache) -> None:
    src = await _azure(cache)
    with respx.mock(base_url=_API) as mock:
        mock.get(f"/wit/attachments/{_GUID}").mock(
            return_value=Response(200, content=b"\x89PNG", headers={"Content-Type": "image/png"})
        )
        content, kind = await src.fetch_attachment(_GUID)
    await src.close()
    assert content == b"\x89PNG" and kind == "image/png"


async def test_an_azure_attachment_over_the_cap_is_refused(cache: UnifiedCache) -> None:
    src = await _azure(cache)
    with respx.mock(base_url=_API) as mock:
        mock.get(f"/wit/attachments/{_GUID}").mock(
            return_value=Response(200, content=b"x" * (_CAP + 1))
        )
        with pytest.raises(AdapterError, match="larger than"):
            await src.fetch_attachment(_GUID)
    await src.close()


def _s3(**overrides: str) -> S3Store:
    args = {
        "bucket": "my-notes.bucket",
        "key": "vault/notes.json",
        "region": "eu-central-1",
        "access_key_id": "AKIA",
        "secret_access_key": "secret",
        **overrides,
    }
    return S3Store(**args)


def test_a_valid_s3_bucket_and_region_are_accepted() -> None:
    assert _s3().describe() == "s3:my-notes.bucket/vault/notes.json"


@pytest.mark.parametrize(
    "region", ["x@host", "evil.com/", "eu-central-1.evil.com", "eu central 1", "", "US-EAST-1"]
)
def test_an_s3_region_that_could_change_the_host_is_refused(region: str) -> None:
    with pytest.raises(ConfigError):
        _s3(region=region)


@pytest.mark.parametrize(
    "bucket", ["x@host", "evil.com/", "Bucket", "b?x=1", "b#x", "b:443", "-bucket"]
)
def test_an_s3_bucket_that_could_change_the_host_is_refused(bucket: str) -> None:
    with pytest.raises(ConfigError):
        _s3(bucket=bucket)


@pytest.mark.parametrize("file_id", ["../files", "a/b", "id?alt=media", "id#x", ""])
def test_a_google_drive_file_id_must_be_a_drive_id(file_id: str) -> None:
    with pytest.raises(ConfigError):
        GoogleDriveStore(client_id="c", client_secret="s", refresh_token="r", file_id=file_id)


def test_a_google_drive_file_id_is_accepted() -> None:
    store = GoogleDriveStore(
        client_id="c", client_secret="s", refresh_token="r", file_id="1AbC_d-EfGh"
    )
    assert store.describe() == "gdrive:1AbC_d-EfGh"
