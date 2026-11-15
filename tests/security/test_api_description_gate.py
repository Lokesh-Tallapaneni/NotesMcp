"""The generated API description is as private as the API: other machines need a key."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

PATHS = ["/openapi.json", "/docs"]
REMOTE = {"X-Forwarded-For": "127.0.0.1, 203.0.113.9"}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("NOTESMCP_REQUIRE_AUTH", raising=False)
    monkeypatch.setenv("NOTESMCP_TRUST_PROXY_HEADERS", "1")


@pytest.fixture
async def live() -> AsyncIterator[tuple[LiveServer, AggregatorService]]:
    svc = await _build_aggregator()
    async with LiveServer(create_app(service=svc)) as server:
        yield server, svc


@pytest.mark.parametrize("path", PATHS)
async def test_another_machine_without_a_key_is_refused(
    live: tuple[LiveServer, AggregatorService], path: str
) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    response = await server.get(path, headers=REMOTE)
    assert response.status_code == 401


@pytest.mark.parametrize("path", PATHS)
async def test_another_machine_with_a_valid_key_can_read_it(
    live: tuple[LiveServer, AggregatorService], path: str
) -> None:
    server, svc = live
    minted = await ak.mint(svc.cache, label="viewer", scope="read")
    response = await server.get(path, headers={**REMOTE, "Authorization": f"Bearer {minted.token}"})
    assert response.status_code == 200


@pytest.mark.parametrize("path", PATHS)
async def test_this_machine_still_reads_it_without_a_key(
    live: tuple[LiveServer, AggregatorService], path: str
) -> None:
    server, _ = live
    assert (await server.get(path)).status_code == 200
