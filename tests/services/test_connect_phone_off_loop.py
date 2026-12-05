"""Looking up this computer's addresses (a DNS call that can hang) never stalls the event loop."""

from __future__ import annotations

import asyncio
import socket
import time
from typing import Any

import pytest

from notesmcp.services import connect_phone


async def test_local_addresses_resolve_off_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow_getaddrinfo(*_args: Any, **_kwargs: Any) -> list[Any]:
        time.sleep(0.3)
        return [(socket.AF_INET, socket.SOCK_DGRAM, 0, "", ("10.1.2.3", 0))]

    monkeypatch.setattr(connect_phone.socket, "getaddrinfo", slow_getaddrinfo)
    ticks = 0
    stop = asyncio.Event()

    async def ticker() -> None:
        nonlocal ticks
        while not stop.is_set():
            await asyncio.sleep(0.01)
            ticks += 1

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0)
    found = await connect_phone.local_addresses()
    stop.set()
    await task
    assert "10.1.2.3" in found
    assert ticks >= 10
