"""Every HTTP adapter shares one TLS context, loaded off the event loop before a search needs it."""

from __future__ import annotations

import httpx
import pytest

from notesmcp.adapters import _http_base
from notesmcp.adapters._http_base import shared_tls_context, warm_tls_context


@pytest.fixture
def counted_contexts(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = httpx.create_ssl_context

    def counting(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(_http_base.httpx, "create_ssl_context", counting)
    shared_tls_context.cache_clear()
    yield calls
    shared_tls_context.cache_clear()


def test_the_tls_context_is_built_once_and_shared(counted_contexts: list[int]) -> None:
    assert shared_tls_context() is shared_tls_context()
    assert len(counted_contexts) == 1


async def test_warming_loads_the_context_once_however_often_it_is_asked(
    counted_contexts: list[int],
) -> None:
    await warm_tls_context()
    await warm_tls_context()
    assert len(counted_contexts) == 1
