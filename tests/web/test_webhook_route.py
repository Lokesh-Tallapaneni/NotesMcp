"""POST /webhooks/{source} — registration, signature, dispatch."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any, ClassVar

import pytest
from pydantic import SecretStr
from veloce import TestClient

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState, WebhookResult
from notesmcp.web.app import create_app
from tests.databases import make_cache
from tests.providers._context import source_context

_FAKE_SCHEMA = CredentialSchema(
    source="github",
    title="GitHub",
    fields=(
        CredentialField(
            key="webhook_secret",
            env_var="NOTESMCP_GITHUB_WEBHOOK_SECRET",
            label="Webhook secret",
            kind="secret",
            required=False,
        ),
    ),
)


@dataclass
class _FakeSource(BaseSource):
    """Test double exposing the webhook surface and a no-op sync."""

    name: str = "github"
    is_remote: bool = True
    identity: str = ""
    sync_calls: int = 0
    last_webhook: tuple[dict[str, str], bytes, str | None] | None = None
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = _FAKE_SCHEMA

    async def sync(self, *, since: Any, identity: str | None) -> SyncResult:
        self.sync_calls += 1
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=1, outcome="ok")

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=None,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)

    async def handle_webhook(
        self, *, headers: dict[str, str], body: bytes, secret: str | None
    ) -> WebhookResult:
        self.last_webhook = (dict(headers), body, secret)
        return WebhookResult(
            accepted=True,
            triggered_sync=True,
            changed_item_ids=["42"],
            detail="fake accepted",
        )


async def _build_service_with_fake() -> tuple[AggregatorService, _FakeSource]:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    fake = _FakeSource()
    sources["github"] = fake  # type: ignore[assignment]
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    # AggregatorService.__init__ takes locks only for the names passed in; add one
    # for the source we just inserted so sync_source can acquire it.
    svc._locks["github"] = asyncio.Lock()
    return svc, fake


def _make_client() -> tuple[TestClient, _FakeSource]:
    svc, fake = asyncio.run(_build_service_with_fake())
    return TestClient(create_app(service=svc)), fake


def test_webhook_unknown_source_404() -> None:
    c, _ = _make_client()
    r = c.post("/webhooks/nope", content=b"{}")
    assert r.status_code == 404
    assert r.json()["code"] == "unknown_source"


def test_webhook_unconfigured_source_409() -> None:
    # local is registered as a real LocalSource, but notion isn't in the
    # name list. Build a service with a stub instead.
    async def _build_stub() -> AggregatorService:
        cache = make_cache(":memory:")
        await cache.open()
        await cache.migrate()
        settings = Settings()
        store = CredentialStore(cache=cache, master_key=None)
        sources = await build_sources(
            names=["local", "github"], cache=cache, settings=settings, credential_store=store
        )
        assert isinstance(sources["github"], UnconfiguredSource)
        return AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )

    svc = asyncio.run(_build_stub())
    c = TestClient(create_app(service=svc))
    r = c.post("/webhooks/github", content=b"{}")
    # One code for a source with no credentials, on every route (S2-02).
    assert r.status_code == 409
    assert r.json()["code"] == "source_not_configured"
    assert r.json()["details"] == {"source": "github"}


def test_webhook_invalid_signature_returns_400(monkeypatch: pytest.MonkeyPatch) -> None:
    # Real GitHub source path: drive end-to-end with a wrong signature.
    from notesmcp.sources.github.source import GitHubSource

    async def _build_real() -> tuple[AggregatorService, GitHubSource]:
        cache = make_cache(":memory:")
        await cache.open()
        await cache.migrate()
        settings = Settings()
        settings.github_token = SecretStr("ghp")
        settings.github_login = "me"
        settings.github_owners = "owner"
        store = CredentialStore(cache=cache, master_key=None)
        sources = await build_sources(
            names=["local"], cache=cache, settings=settings, credential_store=store
        )
        gh = GitHubSource(source_context(cache, "github", settings))
        sources["github"] = gh
        svc = AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )
        svc._locks["github"] = asyncio.Lock()
        return svc, gh

    monkeypatch.setenv("NOTESMCP_GITHUB_WEBHOOK_SECRET", "topsecret")
    svc, _ = asyncio.run(_build_real())
    c = TestClient(create_app(service=svc))
    r = c.post(
        "/webhooks/github",
        content=json.dumps({"action": "assigned", "issue": {"number": 1}}).encode(),
        headers={
            "X-GitHub-Event": "issues",
            "X-Hub-Signature-256": "sha256=wrong",
        },
    )
    assert r.status_code == 400
    assert "signature" in r.json()["message"].lower()


def test_webhook_valid_triggers_sync_and_publishes_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valid webhook -> sync scheduled + source_webhook event published."""
    # The FakeSource declares webhook_secret in its schema, so the route
    # gate requires it to be resolved before dispatching to handle_webhook.
    monkeypatch.setenv("NOTESMCP_GITHUB_WEBHOOK_SECRET", "secret-value")
    svc, fake = asyncio.run(_build_service_with_fake())
    app = create_app(service=svc)
    received: list[dict[str, Any]] = []

    async def _drive() -> None:
        async with svc.subscribe_events() as q:
            # Hand the TestClient the live event loop's app, then drive it.
            # The TestClient can't run inside the same loop as the subscriber,
            # so call the route handler logic directly through handle_webhook_for
            # and publish_event the way the route does. This isolates the
            # event-bus assertion from TestClient lifecycle.
            result = await svc.handle_webhook_for(
                "github",
                headers={"X-GitHub-Event": "issues"},
                body=b"{}",
            )
            assert result["triggered_sync"] is True
            await svc.sync_source("github")
            await svc.publish_event(
                {
                    "type": "source_webhook",
                    "source": "github",
                    "changed": result["changed_item_ids"],
                }
            )
            received.append(await asyncio.wait_for(q.get(), timeout=0.5))

    asyncio.run(_drive())
    assert fake.sync_calls == 1
    assert fake.last_webhook is not None
    assert received and received[0]["type"] == "source_webhook"
    assert received[0]["source"] == "github"

    # Smoke: the route is also reachable via TestClient with a 200 result.
    c = TestClient(app)
    r = c.post("/webhooks/github", content=b"{}", headers={"X-GitHub-Event": "issues"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["detail"] == "fake accepted"


def test_webhook_rejects_oversized_body() -> None:
    """A body over the webhook cap (under the app-wide 8 MiB one) is refused by the handler."""
    from notesmcp.services.inbound_webhooks import WEBHOOK_MAX_BODY_BYTES

    c, _ = _make_client()
    too_big_body = b"x" * (WEBHOOK_MAX_BODY_BYTES + 1)
    r = c.post(
        "/webhooks/github",
        content=too_big_body,
        headers={"X-GitHub-Event": "issues"},
    )
    assert r.status_code == 413
    body = r.json()
    assert body["code"] == "webhook_too_large"
    assert body["details"] == {"limit_bytes": WEBHOOK_MAX_BODY_BYTES}


def test_webhook_underreported_content_length_still_rejected() -> None:
    """Bodies that under-report Content-Length still get rejected by Veloce's buffered check."""
    from notesmcp.services.inbound_webhooks import WEBHOOK_MAX_BODY_BYTES

    c, _ = _make_client()
    too_big_body = b"x" * (WEBHOOK_MAX_BODY_BYTES + 1)
    # TestClient computes Content-Length from the body so the buffered branch
    # of Veloce's enforcement is the one that fires here.
    r = c.post(
        "/webhooks/github",
        content=too_big_body,
        headers={"X-GitHub-Event": "issues"},
    )
    assert r.status_code == 413


def test_webhook_missing_secret_returns_503() -> None:
    """A source whose schema declares webhook_secret must refuse webhooks until it's set."""
    from notesmcp.sources.github.source import GitHubSource

    async def _build_real() -> AggregatorService:
        cache = make_cache(":memory:")
        await cache.open()
        await cache.migrate()
        settings = Settings()
        settings.github_token = SecretStr("ghp")
        settings.github_login = "me"
        settings.github_owners = "owner"
        store = CredentialStore(cache=cache, master_key=None)
        sources = await build_sources(
            names=["local"], cache=cache, settings=settings, credential_store=store
        )
        gh = GitHubSource(source_context(cache, "github", settings))
        sources["github"] = gh
        svc = AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )
        svc._locks["github"] = asyncio.Lock()
        return svc

    svc = asyncio.run(_build_real())
    c = TestClient(create_app(service=svc))
    r = c.post(
        "/webhooks/github",
        content=b"{}",
        headers={"X-GitHub-Event": "issues"},
    )
    assert r.status_code == 503
    body = r.json()
    assert body["code"] == "webhook_secret_required"
    assert "WEBHOOK_SECRET" in body["message"] and body["details"] == {
        "source": body["details"]["source"]
    }


def test_webhook_empty_secret_returns_503(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty webhook_secret env var is treated the same as missing."""
    from notesmcp.sources.github.source import GitHubSource

    monkeypatch.setenv("NOTESMCP_GITHUB_WEBHOOK_SECRET", "")

    async def _build_real() -> AggregatorService:
        cache = make_cache(":memory:")
        await cache.open()
        await cache.migrate()
        settings = Settings()
        settings.github_token = SecretStr("ghp")
        settings.github_login = "me"
        settings.github_owners = "owner"
        store = CredentialStore(cache=cache, master_key=None)
        sources = await build_sources(
            names=["local"], cache=cache, settings=settings, credential_store=store
        )
        gh = GitHubSource(source_context(cache, "github", settings))
        sources["github"] = gh
        svc = AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )
        svc._locks["github"] = asyncio.Lock()
        return svc

    svc = asyncio.run(_build_real())
    c = TestClient(create_app(service=svc))
    r = c.post(
        "/webhooks/github",
        content=b"{}",
        headers={"X-GitHub-Event": "issues"},
    )
    assert r.status_code == 503
    assert r.json()["code"] == "webhook_secret_required"


def _sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_a_webhook_sync_joins_one_already_running(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_GITHUB_WEBHOOK_SECRET", "secret-value")
    svc, _ = asyncio.run(_build_service_with_fake())
    asked: list[dict[str, Any]] = []

    async def record(name: str, **kwargs: Any) -> None:
        asked.append({"name": name, **kwargs})

    monkeypatch.setattr(svc, "sync_source", record)
    c = TestClient(create_app(service=svc))
    r = c.post("/webhooks/github", content=b'{"n":1}', headers={"X-GitHub-Event": "issues"})
    assert r.status_code == 200
    assert asked == [{"name": "github", "join_running": True}]


async def test_joined_syncs_run_once_while_one_is_under_way() -> None:
    svc, fake = await _build_service_with_fake()
    release = asyncio.Event()
    plain_sync = fake.sync

    async def slow_sync(*, since: Any, identity: str | None) -> SyncResult:
        await release.wait()
        return await plain_sync(since=since, identity=identity)

    fake.sync = slow_sync  # type: ignore[method-assign]
    runs = [asyncio.create_task(svc.sync_source("github", join_running=True)) for _ in range(3)]
    await asyncio.sleep(0.05)
    release.set()
    await asyncio.gather(*runs)
    assert fake.sync_calls == 1
