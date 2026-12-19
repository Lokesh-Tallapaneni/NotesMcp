"""Tests for DropboxStore."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response

from notesmcp.adapters.blob.store import BlobStat, BlobStore
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.sources.blob.dropbox_store import DropboxStore

_PROBE_URL = "https://api.dropboxapi.com/2/users/get_current_account"
_DOWNLOAD_URL = "https://content.dropboxapi.com/2/files/download"
_UPLOAD_URL = "https://content.dropboxapi.com/2/files/upload"

_TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
_PATH = "/notesmcp.json"


def _new_store(path: str = _PATH) -> DropboxStore:
    return DropboxStore(app_key="k", app_secret="s", refresh_token="r", path=path)


def _make_store() -> DropboxStore:
    """A store whose token exchange succeeds; call inside an active respx mock."""
    respx.post(_TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": "a", "expires_in": 14400})
    )
    return _new_store()


@respx.mock
@pytest.mark.asyncio
async def test_open_close_probe_ok() -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(200))
    store = _make_store()
    await store.open()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_401_raises_config_error() -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(401))
    store = _make_store()
    with pytest.raises(ConfigError):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_open_probe_5xx_raises_adapter_error() -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(500))
    store = _make_store()
    with pytest.raises(AdapterError):
        await store.open()


@respx.mock
@pytest.mark.asyncio
async def test_download_returns_bytes() -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(200))
    respx.post(_DOWNLOAD_URL, name="download").mock(return_value=Response(200, content=b'{"x":1}'))
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result == b'{"x":1}'
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_download_path_not_found_returns_none() -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(200))
    respx.post(_DOWNLOAD_URL, name="download").mock(
        return_value=Response(
            409,
            json={
                "error_summary": "path/not_found/..",
                "error": {".tag": "path", "path": {".tag": "not_found"}},
            },
        )
    )
    store = _make_store()
    await store.open()
    result = await store.download()
    assert result is None
    await store.close()


@pytest.mark.parametrize(
    "response",
    [
        Response(
            409,
            json={
                "error_summary": "path/restricted_content/",
                "error": {".tag": "path", "path": {".tag": "restricted_content"}},
            },
        ),
        Response(409, json={"error_summary": "unsupported_file/..", "error": {".tag": "x"}}),
        Response(409, text="<html>conflict</html>"),
        Response(409),
    ],
)
@respx.mock
@pytest.mark.asyncio
async def test_download_other_409_is_a_failure_naming_the_cause(response: Response) -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(200))
    respx.post(_DOWNLOAD_URL, name="download").mock(return_value=response)
    store = _make_store()
    await store.open()
    with pytest.raises(AdapterError, match="409"):
        await store.download()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_download_500_raises() -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(200))
    respx.post(_DOWNLOAD_URL, name="download").mock(return_value=Response(500))
    store = _make_store()
    await store.open()
    with pytest.raises(AdapterError):
        await store.download()
    await store.close()


@respx.mock
@pytest.mark.asyncio
async def test_upload_posts_content() -> None:
    respx.post(_PROBE_URL, name="probe").mock(return_value=Response(200))
    upload_route = respx.post(_UPLOAD_URL, name="upload").mock(return_value=Response(200))
    store = _make_store()
    await store.open()
    payload = b'{"items":[]}'
    await store.upload(payload)
    await store.close()

    assert upload_route.called
    req = upload_route.calls.last.request
    assert req.content == payload
    arg = json.loads(req.headers["Dropbox-API-Arg"])
    assert arg["mode"] == "overwrite"
    assert arg["path"] == _PATH


def test_satisfies_blob_store_protocol() -> None:
    store = _new_store("/x.json")
    assert isinstance(store, BlobStore)


@respx.mock
@pytest.mark.parametrize(
    ("answer", "stat"),
    [
        (Response(200, json={"size": 2048, "rev": "015f"}), BlobStat(2048, "015f")),
        (Response(409, json={"error_summary": "path/not_found/.."}), None),
    ],
)
async def test_stat_reads_metadata_without_downloading(
    answer: Response, stat: BlobStat | None
) -> None:
    respx.post(_PROBE_URL).mock(return_value=Response(200))
    meta = respx.post("https://api.dropboxapi.com/2/files/get_metadata").mock(return_value=answer)
    download = respx.post("https://content.dropboxapi.com/2/files/download")
    store = _make_store()
    await store.open()
    assert await store.stat() == stat
    await store.close()
    assert meta.called and not download.called
