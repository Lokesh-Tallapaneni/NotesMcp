"""Live two-agent demo for the agent-to-agent messaging surface.

Run AFTER restarting the PM2 server with this branch checked out. Mints two
API keys on the running NotesMCP instance, simulates Claude and Codex
talking, and asserts the full round-trip (send -> wait -> reply -> ack).

Usage::

    uv run python scripts/agent_messaging_demo.py

Exits non-zero if any assertion fails. Designed to double as a smoke test.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from typing import Any

import httpx

BASE_URL = "http://127.0.0.1:8765"


async def _mint(client: httpx.AsyncClient, label: str) -> str:
    """Mint a fresh API key on the running server via /settings/security/api-keys.

    Uses the master key (loaded by the PM2 process) as the login passphrase.
    Returns the full bearer token.
    """
    # The demo runs against a live server that has a master key on disk; we
    # read it here so we can log in.
    import os

    master_key_path = (
        os.path.expandvars(r"%LOCALAPPDATA%\notesmcp\master.key")
        if os.name == "nt"
        else os.path.expanduser("~/.local/share/notesmcp/master.key")
    )
    with open(master_key_path, encoding="utf-8") as f:
        master_key = f.read().strip()

    # Login -> cookie -> POST mint.
    cookies = httpx.Cookies()
    r = await client.post(
        f"{BASE_URL}/settings/login",
        data={"passphrase": master_key, "next": "/settings/security/api-keys"},
        cookies=cookies,
        follow_redirects=False,
    )
    assert r.status_code == 303, f"login failed: {r.status_code} {r.text[:200]}"
    cookies.update(r.cookies)

    r = await client.post(
        f"{BASE_URL}/settings/security/api-keys",
        data={"label": label},
        cookies=cookies,
        follow_redirects=False,
    )
    assert r.status_code == 200, f"mint failed: {r.status_code} {r.text[:200]}"
    # The minted token is rendered once in the response HTML; extract.
    import re

    m = re.search(r"nmcp_[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", r.text)
    assert m, "no token found in mint response"
    return m.group(0)


async def _post(
    client: httpx.AsyncClient, token: str, path: str, body: dict[str, Any]
) -> dict[str, Any]:
    r = await client.post(
        f"{BASE_URL}{path}",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=70.0,
    )
    assert r.status_code == 200, f"{path} -> {r.status_code} {r.text[:300]}"
    return r.json()


async def main() -> None:
    async with httpx.AsyncClient() as client:
        # Health probe.
        r = await client.get(f"{BASE_URL}/health")
        assert r.status_code == 200, "server is not running"

        print("[demo] minting two API tokens (claude, codex)...")
        claude_token = await _mint(client, "claude-demo")
        codex_token = await _mint(client, "codex-demo")
        print(f"[demo]   claude: {claude_token[:20]}...")
        print(f"[demo]   codex:  {codex_token[:20]}...")

        # Both agents register their display names.
        print("[demo] both agents register...")
        claude_reg = await _post(
            client, claude_token, "/api/v1/agents/register", {"display_name": "Claude"}
        )
        codex_reg = await _post(
            client, codex_token, "/api/v1/agents/register", {"display_name": "Codex"}
        )
        claude_prefix = claude_reg["prefix"]
        codex_prefix = codex_reg["prefix"]
        print(f"[demo]   claude prefix = {claude_prefix}")
        print(f"[demo]   codex  prefix = {codex_prefix}")

        # Concurrent: Codex blocks on recv(wait_secs=10); Claude sends after 200ms.
        print("[demo] Codex parks on agent_recv(wait_secs=10)...")
        print("[demo] Claude sends a message 200ms later...")

        async def _codex_wait() -> dict[str, Any]:
            return await _post(
                client,
                codex_token,
                "/api/v1/agents/recv",
                {"wait_secs": 10},
            )

        async def _claude_send() -> dict[str, Any]:
            await asyncio.sleep(0.2)
            return await _post(
                client,
                claude_token,
                "/api/v1/agents/send",
                {"to_prefix": codex_prefix, "body": "hi codex - claude here"},
            )

        t0 = time.monotonic()
        recv_result, _send_result = await asyncio.gather(_codex_wait(), _claude_send())
        elapsed = time.monotonic() - t0
        msg = recv_result["messages"][0]
        assert msg["body"] == "hi codex - claude here", msg
        assert msg["from_prefix"] == claude_prefix, msg
        print(
            f"[demo] [OK] Codex woke up in {elapsed * 1000:.0f}ms - got "
            f"{json.dumps(msg['body'])} from {msg['from_prefix']}"
        )

        # Codex acks and replies.
        print("[demo] Codex acks the message and sends a reply...")
        ack_result = await _post(
            client, codex_token, "/api/v1/agents/ack", {"message_ids": [msg["id"]]}
        )
        assert ack_result["acked_at"], ack_result
        reply_result = await _post(
            client,
            codex_token,
            "/api/v1/agents/send",
            {
                "to_prefix": claude_prefix,
                "body": "hi back - codex here",
                "reply_to": msg["id"],
            },
        )
        print(f"[demo] [OK] reply id = {reply_result['id']}")

        # Claude polls for the reply (async - no wait).
        print("[demo] Claude polls inbox...")
        claude_inbox = await _post(client, claude_token, "/api/v1/agents/recv", {"wait_secs": 0})
        reply = claude_inbox["messages"][0]
        assert reply["body"] == "hi back - codex here", reply
        assert reply["reply_to"] == msg["id"], reply
        assert reply["from_prefix"] == codex_prefix, reply
        print("[demo] [OK] Claude got reply, threaded to original")

        # Pagination history check.
        print("[demo] agent_list_messages history check...")
        history = await client.get(
            f"{BASE_URL}/api/v1/agents/messages",
            params={"with_prefix": codex_prefix},
            headers={"Authorization": f"Bearer {claude_token}"},
        )
        assert history.status_code == 200, history.text
        rows = history.json()["messages"]
        assert len(rows) == 2, rows
        print(f"[demo] [OK] history shows {len(rows)} messages (both directions)")

        # Cleanup tokens so the demo is idempotent.
        print("[demo] all checks passed [OK]")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except AssertionError as e:
        print(f"[demo] FAILED: {e}", file=sys.stderr)
        sys.exit(1)
