"""Tests for S3Store."""

from __future__ import annotations

import pytest
import respx
from httpx import Response

from notesmcp.adapters.blob.store import BlobStat, BlobStore
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.sources.blob.s3_store import S3Store

_BUCKET = "mybucket"
_KEY = "notesmcp.json"
_REGION = "us-east-1"
_AKID = "AKID"
_SECRET = "secret"
_URL = f"https://{_BUCKET}.s3.{_REGION}.amazonaws.com/{_KEY}"


def _make_store() -> S3Store:
    return S3Store(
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
        respx.head(_URL).mock(side_effect=httpx.ConnectError("no route"))
        with pytest.raises(AdapterError):
            await store.open()
    assert store._http is None


@pytest.mark.asyncio
async def test_open_auth_failure_releases_the_http_client() -> None:
    store = _make_store()
    with respx.mock:
        respx.head(_URL).mock(return_value=Response(403))
        respx.get(_URL).mock(return_value=Response(403))
        with pytest.raises(ConfigError):
            await store.open()
    assert store._http is None


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_404_ok() -> None:
    respx.head(_URL, name="probe").mock(return_value=Response(404))
    store = _make_store()
    await store.open()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_200_ok() -> None:
    respx.head(_URL, name="probe").mock(return_value=Response(200))
    store = _make_store()
    await store.open()
    await store.close()


@respx.mock
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "says"),
    [
        ("AccessDenied", "s3:ListBucket"),
        ("InvalidAccessKeyId", "403 InvalidAccessKeyId"),
        ("SignatureDoesNotMatch", "403 SignatureDoesNotMatch"),
    ],
)
async def test_open_probe_403_names_the_reason(code: str, says: str) -> None:
    respx.head(_URL, name="probe").mock(return_value=Response(403))
    body = f"<Error><Code>{code}</Code><Message>no</Message></Error>"
    respx.get(_URL, name="why").mock(return_value=Response(403, text=body))
    store = _make_store()
    with pytest.raises(ConfigError, match=says):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_500_raises_adapter_error() -> None:
    respx.head(_URL, name="probe").mock(return_value=Response(500))
    store = _make_store()
    with pytest.raises(AdapterError):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_download_returns_bytes() -> None:
    respx.head(_URL, name="probe").mock(return_value=Response(200))
    respx.get(_URL, name="get").mock(return_value=Response(200, content=b"data"))
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result == b"data"
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_download_404_returns_none() -> None:
    respx.head(_URL, name="probe").mock(return_value=Response(200))
    respx.get(_URL, name="get").mock(return_value=Response(404))
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result is None
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_upload_puts_object() -> None:
    respx.head(_URL, name="probe").mock(return_value=Response(200))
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
    respx.head(_URL, name="probe").mock(return_value=Response(404))
    dl_route = respx.get(_URL, name="get").mock(return_value=Response(200, content=b"blob"))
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
    assert isinstance(store, BlobStore)


@respx.mock
@pytest.mark.parametrize(
    ("answer", "stat"),
    [
        (
            Response(200, headers={"Content-Length": "1234", "ETag": '"9b2c"'}),
            BlobStat(1234, '"9b2c"'),
        ),
        (Response(404), None),
    ],
)
async def test_stat_reads_the_object_head_without_downloading(
    answer: Response, stat: BlobStat | None
) -> None:
    head = respx.head(_URL, name="head").mock(return_value=answer)
    get = respx.get(_URL, name="get").mock(return_value=Response(200, content=b"x" * 10))
    store = _make_store()
    await store.open()
    assert await store.stat() == stat
    await store.close()
    assert head.call_count == 2 and not get.called


@respx.mock
async def test_a_session_token_is_sent_and_signed() -> None:
    from notesmcp.sources.blob.s3_store import S3Store

    route = respx.head(_URL).mock(return_value=Response(200))
    store = S3Store(
        bucket="mybucket",
        key="notesmcp.json",
        region="us-east-1",
        access_key_id=_AKID,
        secret_access_key="secret",
        session_token="tok123",
    )
    await store.open()
    await store.close()
    request = route.calls.last.request
    assert request.headers["x-amz-security-token"] == "tok123"
    assert "x-amz-security-token" in request.headers["authorization"]


@respx.mock
async def test_the_request_path_is_the_path_that_was_signed() -> None:
    from notesmcp.sources.blob.s3_store import S3Store

    route = respx.head(url__regex=r".*").mock(return_value=Response(200))
    store = S3Store(
        bucket="my.dotted.bucket",
        key="a (b)+c=d.json",
        region="eu-west-1",
        access_key_id=_AKID,
        secret_access_key="secret",
    )
    await store.open()
    await store.close()
    url = route.calls.last.request.url
    assert url.host == "s3.eu-west-1.amazonaws.com"
    assert url.raw_path == b"/my.dotted.bucket/a%20%28b%29%2Bc%3Dd.json"


@respx.mock
@pytest.mark.parametrize(("retry_after", "status", "tries"), [("2", 200, 2), ("3600", 503, 1)])
async def test_a_blob_request_is_retried_once_after_a_short_wait(
    monkeypatch: pytest.MonkeyPatch, retry_after: str, status: int, tries: int
) -> None:
    from notesmcp.adapters.blob import http_store

    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(http_store, "_retry_sleep", fake_sleep)
    respx.head(_URL).mock(return_value=Response(200))
    get = respx.get(_URL).mock(
        side_effect=[
            Response(503, headers={"Retry-After": retry_after}),
            Response(200, content=b"ok"),
        ]
    )
    store = _make_store()
    await store.open()
    if status == 200:
        assert await store.download() == b"ok"
    else:
        with pytest.raises(AdapterError, match="503"):
            await store.download()
    await store.close()
    assert get.call_count == tries
    assert waits == ([2.0] if tries == 2 else [])
