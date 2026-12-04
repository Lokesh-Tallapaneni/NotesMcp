"""Reverting an agent's snooze restores what was there, even if that snooze has since run out."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"


def _agent(client: TestClient) -> dict[str, str]:  # noqa: F811
    cache = client.app.state.service.cache
    token = asyncio.run(ak.mint(cache, label="bot", scope="write", kind="agent")).token
    return {**H, "Authorization": f"Bearer {token}"}


def _item(client: TestClient) -> str:  # noqa: F811
    r = client.post(f"{P}/items", json={"title": "Snoozed once", "is_task": True}, headers=H)
    return str(r.json()["id"])


def _set_snooze_directly(client: TestClient, item: str, when: datetime | None) -> None:  # noqa: F811
    async def go() -> None:
        async with client.app.state.service.cache.connect() as conn:
            await conn.execute(
                "UPDATE items SET snoozed_until = ? WHERE id = ?",
                (when.isoformat() if when else None, item),
            )

    asyncio.run(go())


def _agent_snoozes(client: TestClient, item: str) -> int:  # noqa: F811
    until = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    client.patch(f"{P}/items/{item}", json={"snoozed_until": until}, headers=_agent(client))
    changes = client.get(f"{P}/inbox/changes", headers=H).json()["changes"]
    return int(next(c["id"] for c in changes if c["op"] == "snooze"))


def _snoozed_until(client: TestClient, item: str):  # noqa: F811
    return client.get(f"{P}/items/{item}", headers=H).json()["item"]["snoozed_until"]


def test_reverting_over_a_snooze_that_already_ran_out_unsnoozes_the_item(
    client: TestClient,  # noqa: F811
) -> None:
    item = _item(client)
    _set_snooze_directly(client, item, datetime.now(UTC) - timedelta(days=2))
    change = _agent_snoozes(client, item)
    r = client.post(f"{P}/inbox/changes/{change}/revert", json={}, headers=H)
    assert r.status_code == 200
    assert _snoozed_until(client, item) is None


def test_reverting_a_snooze_over_a_live_one_restores_the_live_one(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    earlier = datetime.now(UTC) + timedelta(days=1)
    _set_snooze_directly(client, item, earlier)
    change = _agent_snoozes(client, item)
    assert client.post(f"{P}/inbox/changes/{change}/revert", json={}, headers=H).status_code == 200
    restored = datetime.fromisoformat(_snoozed_until(client, item))
    assert abs((restored - earlier).total_seconds()) < 2


def test_reverting_a_snooze_on_an_unsnoozed_item_unsnoozes_it(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    change = _agent_snoozes(client, item)
    assert client.post(f"{P}/inbox/changes/{change}/revert", json={}, headers=H).status_code == 200
    assert _snoozed_until(client, item) is None
