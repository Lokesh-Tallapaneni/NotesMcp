"""A real local server and helpers for the listen and channel tests."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import httpx

from notesmcp.agents import messaging
from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak


async def until(check: Callable[[], Any], timeout: float = 10) -> Any:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        value = check()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.05)


async def agent_key(svc: AggregatorService, name: str) -> ak.MintedKey:
    minted = await ak.mint(svc.cache, label=name, scope="write", kind="agent")
    await messaging.register(svc.cache, prefix=minted.prefix, display_name=name)
    return minted


async def send_as_local(base_url: str, to: str, body: str) -> str:
    """Send from the person at this computer (loopback, no key); returns the message id."""
    async with httpx.AsyncClient(base_url=base_url) as client:
        r = await client.post(
            "/api/v1/agents/send",
            json={"to_prefix": to, "body": body},
            headers={"X-Requested-With": "NotesMCP"},
        )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])
