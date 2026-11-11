"""Tests for _S3Store."""

from __future__ import annotations

import pytest
import respx
from httpx import Response

from notesmcp.adapters.blob._store import _BlobStore
from notesmcp.adapters.blob.s3_store import _S3Store
from notesmcp.core.errors import AdapterError, ConfigError

_BUCKET = "mybucket"
_KEY = "notesmcp.json"
_REGION = "us-east-1"
_AKID = "AKID"
_SECRET = "secret"
_URL = f"https://{_BUCKET}.s3.{_REGION}.amazonaws.com/{_KEY}"


def _make_store() -> _S3Store:
    return _S3Store(
        bucket=_BUCKET,
        key=_KEY,
        region=_REGION,
        access_key_id=_AKID,
        secret_access_key=_SECRET,
    )


@pytest.mark.asyncio
async def test_failed_open_releases_the_http_client() -> None:
    import httpx

    store = _make_store()
    with respx.mock:
        respx.get(_URL).mock(side_effect=httpx.ConnectError("no route"))
        with pytest.raises(AdapterError):
            await store.open()
    assert store._http is None


@pytest.mark.asyncio
async def test_open_auth_failure_releases_the_http_client() -> None:
    store = _make_store()
    with respx.mock:
        respx.get(_URL).mock(return_value=Response(403))
        with pytest.raises(ConfigError):
            await store.open()
    assert store._http is None


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_404_ok() -> None:
    respx.get(_URL, name="probe").mock(return_value=Response(404))
    store = _make_store()
    await store.open()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_200_ok() -> None:
    respx.get(_URL, name="probe").mock(return_value=Response(200, content=b"data"))
    store = _make_store()
    await store.open()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_403_raises_config_error() -> None:
    respx.get(_URL, name="probe").mock(return_value=Response(403))
    store = _make_store()
    with pytest.raises(ConfigError):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_500_raises_adapter_error() -> None:
    respx.get(_URL, name="probe").mock(return_value=Response(500))
    store = _make_store()
    with pytest.raises(AdapterError):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_download_returns_bytes() -> None:
    respx.get(_URL, name="get").mock(side_effect=[Response(200), Response(200, content=b"data")])
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result == b"data"
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_download_404_returns_none() -> None:
    respx.get(_URL, name="get").mock(side_effect=[Response(200), Response(404)])
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result is None
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_upload_puts_object() -> None:
    respx.get(_URL, name="probe").mock(return_value=Response(200))
    put_route = respx.put(_URL, name="put").mock(return_value=Response(200))
    store = _make_store()
    await store.open()
    payload = b'{"items":[]}'
    await store.upload(payload)
    await store.close()

    assert put_route.called
    assert put_route.calls.last.request.content == payload


@respx.mock
@pytest.mark.asyncio
async def test_request_is_sigv4_signed() -> None:
    dl_route = respx.get(_URL, name="get").mock(
        side_effect=[Response(404), Response(200, content=b"blob")]
    )
    store = _make_store()
    await store.open()
    await store.download()
    await store.close()

    req = dl_route.calls.last.request
    auth = req.headers["authorization"]
    assert auth.startswith(f"AWS4-HMAC-SHA256 Credential={_AKID}/")
    assert "x-amz-date" in req.headers
    assert "x-amz-content-sha256" in req.headers


def test_satisfies_blob_store_protocol() -> None:
    store = _make_store()
    assert isinstance(store, _BlobStore)
