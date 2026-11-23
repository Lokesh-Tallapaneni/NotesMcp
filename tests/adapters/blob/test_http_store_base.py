"""HttpBlobStoreBase: a store that fails to open leaves no client behind, and errors read alike."""

from __future__ import annotations

import httpx
import pytest

from notesmcp.adapters.blob._http_store import HttpBlobStoreBase
from notesmcp.adapters.blob.dropbox_store import _DropboxStore
from notesmcp.adapters.blob.gdrive_store import _GoogleDriveStore
from notesmcp.adapters.blob.s3_store import _S3Store
from notesmcp.core.errors import AdapterError, ConfigError


def _patch_transport(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    real = httpx.AsyncClient

    def with_token(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(("/oauth2/token", "/token")):
            return httpx.Response(200, json={"access_token": "a", "expires_in": 3600})
        return handler(request)

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(with_token)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


def _stores() -> list[HttpBlobStoreBase]:
    return [
        _DropboxStore(app_key="k", app_secret="s", refresh_token="r", path="/n.json"),
        _GoogleDriveStore(client_id="c", client_secret="s", refresh_token="r", file_id="f1"),
        _S3Store(bucket="b", key="k", region="eu-west-1", access_key_id="a", secret_access_key="s"),
    ]


@pytest.mark.parametrize("index", [0, 1, 2])
async def test_a_rejected_probe_closes_the_client(
    monkeypatch: pytest.MonkeyPatch, index: int
) -> None:
    _patch_transport(monkeypatch, lambda request: httpx.Response(500))
    store = _stores()[index]
    with pytest.raises(AdapterError, match="probe failed: 500"):
        await store.open()
    assert store._http is None


@pytest.mark.parametrize("index", [0, 1, 2])
async def test_an_unreachable_service_closes_the_client_and_names_it(
    monkeypatch: pytest.MonkeyPatch, index: int
) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nope")

    _patch_transport(monkeypatch, boom)
    store = _stores()[index]
    with pytest.raises(AdapterError, match="cannot reach"):
        await store.open()
    assert store._http is None


async def test_bad_credentials_are_a_config_error_and_close_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_transport(monkeypatch, lambda request: httpx.Response(401))
    dropbox = _stores()[0]
    with pytest.raises(ConfigError, match="dropbox auth failed"):
        await dropbox.open()
    assert dropbox._http is None


async def test_s3_forbidden_is_a_config_error_and_closes_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_transport(monkeypatch, lambda request: httpx.Response(403))
    s3 = _stores()[2]
    with pytest.raises(ConfigError, match="403"):
        await s3.open()
    assert s3._http is None


async def test_a_missing_drive_file_is_a_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_transport(monkeypatch, lambda request: httpx.Response(404))
    with pytest.raises(ConfigError, match="not found: f1"):
        await _stores()[1].open()


async def test_using_a_store_before_open_is_an_adapter_error() -> None:
    for store in _stores():
        with pytest.raises(AdapterError, match="not opened"):
            await store.download()


async def test_open_download_upload_and_close_work_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("get_current_account"):
            return httpx.Response(200, json={})
        if request.url.path.endswith("files/download"):
            return httpx.Response(200, content=b"blob")
        return httpx.Response(200)

    _patch_transport(monkeypatch, handler)
    store = _stores()[0]
    await store.open()
    assert await store.download() == b"blob"
    await store.upload(b"new")
    await store.close()
    assert store._http is None


async def test_a_failed_download_names_the_service_and_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("get_current_account"):
            return httpx.Response(200, json={})
        return httpx.Response(503)

    _patch_transport(monkeypatch, handler)
    store = _stores()[0]
    await store.open()
    with pytest.raises(AdapterError, match="dropbox download failed: 503"):
        await store.download()
    await store.close()
