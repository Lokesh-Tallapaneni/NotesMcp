"""Direct tests for the shared ``track_sync`` context manager.

The existing tests/sources/test_*_sync.py exercise the happy-path counts
through each SourceProvider; this file pins the failure-path behavior so any
regression in error translation, duration accounting, or custom retriable
tuples surfaces here first.
"""

from __future__ import annotations

import logging

import httpx
import pytest

from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.providers.contract import SyncResult
from notesmcp.providers.sync import track_sync


@pytest.mark.parametrize(
    ("exc", "shown"),
    [
        # Our own errors keep their sentence; anything else only its type (S6-05).
        (AdapterError(backend="x", message="boom"), "[x] boom"),
        (ConfigError("missing config"), "missing config"),
        (httpx.ReadTimeout("timed out"), "sync failed: ReadTimeout"),
    ],
)
async def test_track_sync_translates_retriable_error_to_failed_result(
    exc: BaseException, shown: str
) -> None:
    async with track_sync("x", logging.getLogger("test")) as state:
        state.upserted = 3
        raise exc

    assert isinstance(state.result, SyncResult)
    assert state.result.outcome == "failed"
    assert state.result.items_upserted == 3
    assert state.result.duration_ms >= 0
    assert state.last_error == shown
    assert state.result.error == state.last_error


async def test_track_sync_ok_path_carries_counts() -> None:
    async with track_sync("x", logging.getLogger("test")) as state:
        state.upserted = 7
        state.deleted = 2

    assert state.result.outcome == "ok"
    assert state.result.items_upserted == 7
    assert state.result.items_deleted == 2
    assert state.last_error is None


async def test_track_sync_custom_retriable_tuple_catches_blob_errors() -> None:
    async with track_sync(
        "blob", logging.getLogger("test"), retriable=(AdapterError, OSError)
    ) as state:
        raise OSError("network down")

    assert state.result.outcome == "failed"
    assert state.last_error == "sync failed: OSError"


async def test_track_sync_propagates_non_retriable_error() -> None:
    with pytest.raises(ValueError, match="bug"):
        async with track_sync("blob", logging.getLogger("test"), retriable=(AdapterError, OSError)):
            raise ValueError("bug")


async def test_a_failed_sync_never_shows_the_request_url_or_its_token() -> None:
    """httpx puts the whole URL in its error text, signed query included; the source card,
    the phone and agent briefings show last_error (S6-05)."""
    url = "https://bucket.example.com/notes.json?X-Amz-Signature=s3cr3t"
    request = httpx.Request("GET", url)
    error = httpx.HTTPStatusError(
        f"Server error '503' for url '{url}'",
        request=request,
        response=httpx.Response(503, request=request),
    )
    async with track_sync("blob", logging.getLogger("test")) as state:
        raise error
    assert state.last_error == "sync failed: HTTPStatusError"
    assert "s3cr3t" not in (state.result.error or "")
