"""Reproduction for production-deployment-plan P19: sync requests must not outlive the client."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
from tests.aggregator.test_service import _NoopSource

HEADERS = {"X-Requested-With": "NotesMCP"}


def _client_with_stuck_source() -> tuple[TestClient, _NoopSource]:
    stuck = _NoopSource("slow")
    stuck.gate = asyncio.Event()  # never set: the sync never finishes

    async def build() -> AggregatorService:
        cache = UnifiedCache(path=":memory:")
        await cache.open()
        await cache.migrate()
        return AggregatorService(
            cache=cache,
            sources={"slow": stuck},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )

    return TestClient(create_app(service=asyncio.run(build()))), stuck


def _post_with_deadline(client: TestClient, path: str, json: dict, deadline: float):
    box: dict[str, object] = {}

    def call() -> None:
        started = time.monotonic()
        box["response"] = client.post(path, json=json, headers=HEADERS)
        box["elapsed"] = time.monotonic() - started

    thread = threading.Thread(target=call, daemon=True)
    thread.start()
    thread.join(deadline)
    return box, thread.is_alive()


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/api/v1/sources/sync", {"source": "slow"}),
        ("/api/v1/sources/sync-source", {"name": "slow"}),
    ],
)
def test_p19_single_source_sync_returns_while_the_sync_is_still_running(
    path: str, payload: dict[str, str]
) -> None:
    client, _ = _client_with_stuck_source()
    box, hung = _post_with_deadline(client, path, payload, deadline=5.0)
    assert not hung, "request is still blocked on the provider sync"
    response = box["response"]
    assert response.status_code == 200  # type: ignore[attr-defined]
    assert box["elapsed"] < 3.0  # type: ignore[operator]
    body = response.json()  # type: ignore[attr-defined]
    outcome = body["results"]["slow"]["outcome"] if "results" in body else body["outcome"]
    assert outcome == "running"


def test_p19_sync_all_also_returns_promptly() -> None:
    client, _ = _client_with_stuck_source()
    box, hung = _post_with_deadline(client, "/api/v1/sources/sync", {}, deadline=5.0)
    assert not hung
    assert box["response"].status_code == 200  # type: ignore[attr-defined]


def test_p19_fast_syncs_still_return_their_result_inline() -> None:
    client, stuck = _client_with_stuck_source()
    stuck.gate.set = stuck.gate.set  # keep the stuck source untouched
    fast = _NoopSource("fast")
    client.app.state.service._sources["fast"] = fast
    client.app.state.service._locks["fast"] = asyncio.Lock()
    body = client.post("/api/v1/sources/sync", json={"source": "fast"}, headers=HEADERS).json()
    assert body["results"]["fast"]["outcome"] == "ok"
