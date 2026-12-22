"""Tests for GoogleDriveStore."""

from __future__ import annotations

import pytest
import respx
from httpx import Response

from notesmcp.adapters.blob.store import BlobStat, BlobStore
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.sources.blob.gdrive_store import GoogleDriveStore

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_FILE_ID = "file123"
_PROBE_URL = f"https://www.googleapis.com/drive/v3/files/{_FILE_ID}"
_DOWNLOAD_URL = f"https://www.googleapis.com/drive/v3/files/{_FILE_ID}"
_UPLOAD_URL = f"https://www.googleapis.com/upload/drive/v3/files/{_FILE_ID}"


def _new_store(file_id: str = _FILE_ID) -> GoogleDriveStore:
    return GoogleDriveStore(client_id="c", client_secret="s", refresh_token="r", file_id=file_id)


def _make_store() -> GoogleDriveStore:
    """A store whose token exchange succeeds; call inside an active respx mock."""
    respx.post(_TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": "a", "expires_in": 3599})
    )
    return _new_store()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_ok() -> None:
    respx.get(_PROBE_URL, name="probe").mock(return_value=Response(200, json={"id": _FILE_ID}))
    store = _make_store()
    await store.open()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_401_raises_config_error() -> None:
    respx.get(_PROBE_URL, name="probe").mock(return_value=Response(401))
    store = _make_store()
    with pytest.raises(ConfigError):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_404_raises_config_error() -> None:
    respx.get(_PROBE_URL, name="probe").mock(return_value=Response(404))
    store = _make_store()
    with pytest.raises(ConfigError, match="file not found"):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_5xx_raises_adapter_error() -> None:
    respx.get(_PROBE_URL, name="probe").mock(return_value=Response(500))
    store = _make_store()
    with pytest.raises(AdapterError):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_download_returns_bytes() -> None:
    def _side_effect(request: respx.models.Request) -> Response:
        if request.url.params.get("alt") == "media":
            return Response(200, content=b'{"x":1}')
        return Response(200, json={"id": _FILE_ID})

    respx.get(_PROBE_URL, name="files").mock(side_effect=_side_effect)
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result == b'{"x":1}'
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_download_empty_file_returns_none() -> None:
    def _side_effect(request: respx.models.Request) -> Response:
        if request.url.params.get("alt") == "media":
            return Response(200, content=b"")
        return Response(200, json={"id": _FILE_ID})

    respx.get(_PROBE_URL, name="files").mock(side_effect=_side_effect)
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result is None
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_download_500_raises() -> None:
    def _side_effect(request: respx.models.Request) -> Response:
        if request.url.params.get("alt") == "media":
            return Response(500)
        return Response(200, json={"id": _FILE_ID})

    respx.get(_PROBE_URL, name="files").mock(side_effect=_side_effect)
    store = _make_store()
    await store.open()
    with pytest.raises(AdapterError):
        await store.download()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_upload_patches_content() -> None:
    respx.get(_PROBE_URL, name="probe").mock(return_value=Response(200, json={"id": _FILE_ID}))
    upload_route = respx.patch(_UPLOAD_URL, name="upload").mock(return_value=Response(200))
    store = _make_store()
    await store.open()
    payload = b'{"items":[]}'
    await store.upload(payload)
    await store.close()

    assert upload_route.called
    req = upload_route.calls.last.request
    assert req.content == payload
    assert req.url.params.get("uploadType") == "media"


def test_satisfies_blob_store_protocol() -> None:
    store = _new_store("x")
    assert isinstance(store, BlobStore)


@respx.mock
@pytest.mark.parametrize(
    ("listed", "stat"),
    [({"size": "4096", "version": "7"}, BlobStat(4096, "7")), ({}, None)],
)
async def test_stat_asks_only_for_the_size_and_version(
    listed: dict[str, str], stat: BlobStat | None
) -> None:
    asked: list[dict[str, str]] = []

    def answer(request: object) -> Response:
        params = dict(request.url.params)  # type: ignore[attr-defined]
        asked.append(params)
        return Response(200, json={"id": _FILE_ID, **listed})

    respx.get(_PROBE_URL).mock(side_effect=answer)
    store = _make_store()
    await store.open()
    assert await store.stat() == stat
    await store.close()
    assert asked[-1] == {"fields": "size,version"}
