"""Write safety: a remote write that the cache cannot mirror, re-reads under the lock, races."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.aggregator.test_remote_writes_extended import (
    _make_svc,
    _seed_remote,
    _Source,
)


class _BodySource(_Source):
    async def set_body(self, *, external_id, external_url, body) -> None:  # type: ignore[no-untyped-def]
        self.calls.append(("set_body", {"external_id": external_id, "body": body}))


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_cache_write_failing_after_a_remote_write_is_logged_and_heals(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = _BodySource("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    synced: list[str] = []
    monkeypatch.setattr(svc._sync, "spawn_on_access_sync", synced.append)

    async def _boom(**_kwargs: Any) -> None:
        raise RuntimeError("cache write failed")

    monkeypatch.setattr(cache, "upsert_item", _boom)
    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(RuntimeError, match="cache write failed"),
    ):
        await svc.set_body("R1", "new body")  # type: ignore[arg-type]
    assert gh.calls == [("set_body", {"external_id": "42", "body": "new body"})]
    drift = [r for r in caplog.records if r.getMessage() == "tag_mirror_drift"]
    assert drift and drift[0].__dict__["op"] == "set_body", caplog.records
    assert synced == ["github"]
