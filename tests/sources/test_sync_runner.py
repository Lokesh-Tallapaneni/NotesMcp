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

from notesmcp.aggregator.provider import SyncResult
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.sources._sync_runner import track_sync


@pytest.mark.parametrize(
    "exc",
    [
        AdapterError(backend="x", message="boom"),
        ConfigError("missing config"),
        httpx.ReadTimeout("timed out"),
    ],
)
async def test_track_sync_translates_retriable_error_to_failed_result(
    exc: BaseException,
) -> None:
    async with track_sync("x", logging.getLogger("test")) as state:
        state.upserted = 3
        raise exc

    assert isinstance(state.result, SyncResult)
    assert state.result.outcome == "failed"
    assert state.result.items_upserted == 3
    assert state.result.duration_ms >= 0
    expected_prefix = f"{type(exc).__name__}: "
    assert state.last_error is not None
    assert state.last_error.startswith(expected_prefix)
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
    assert state.last_error == "OSError: network down"


async def test_track_sync_propagates_non_retriable_error() -> None:
    with pytest.raises(ValueError, match="bug"):
        async with track_sync("blob", logging.getLogger("test"), retriable=(AdapterError, OSError)):
            raise ValueError("bug")
