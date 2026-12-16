"""Serve an app on uvicorn, the server ``notesmcp --web`` runs, for tests that need its behaviour.

Veloce's ``LiveServer`` does not pass a WebSocket close frame sent after ``accept`` to the client
(close codes such as 4001 never arrive), so tests of those codes run here instead.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn


@asynccontextmanager
async def serving(app: Any) -> AsyncIterator[str]:
    """Yield the ``127.0.0.1:port`` the app answers on until the block ends."""
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            # Leave the process's logging alone: a later test in this worker reads uvicorn's logs.
            log_config=None,
            log_level=None,
            lifespan="off",
            # An open push channel notices a disconnect only when it next sends; do not wait on it.
            timeout_graceful_shutdown=1,
        )
    )
    task = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.05)
    assert server.started, "server did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task
