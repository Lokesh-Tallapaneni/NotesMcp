"""A provider's sync state is written once, in ``BaseSource`` (audit P2-1, P2-24)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.providers.base import BaseSource
from notesmcp.registry import lookup

_RESET = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("name", lookup.names())
def test_no_provider_writes_its_own_sync_state(name: str) -> None:
    cls = lookup.load_source_class(name)
    assert issubclass(cls, BaseSource)
    assert cls.sync_state is BaseSource.sync_state


class _Client:
    ratelimit_remaining = 7
    ratelimit_reset_wallclock = _RESET
    next_retry_after = None


class _Source(BaseSource):
    name = "acme"

    def __init__(self, client: _Client | None) -> None:
        self._client = client

    def rate_limited_client(self) -> _Client | None:
        return self._client

    def status_warnings(self) -> tuple[str, ...]:
        return ("column missing",)


def test_the_state_reads_the_clients_rate_limits_and_the_warnings() -> None:
    source = _Source(_Client())
    source.note_sync_failure("boom")
    state = source.sync_state()
    assert (state.ratelimit_remaining, state.ratelimit_resets_at) == (7, _RESET)
    assert state.last_error == "boom"
    assert state.warnings == ("column missing",)


def test_a_source_without_a_client_reports_no_rate_limits() -> None:
    state = _Source(None).sync_state()
    assert (state.ratelimit_remaining, state.ratelimit_resets_at, state.next_retry_after) == (
        None,
        None,
        None,
    )
