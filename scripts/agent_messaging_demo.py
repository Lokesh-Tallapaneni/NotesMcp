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


async def _sign_in(client: httpx.AsyncClient) -> dict[str, str]:
    """Sign in as the owner; returns the headers a session request sends.

    Uses the server's master key (``NOTESMCP_MASTER_KEY``, else ``master.key`` in its config
    folder) as the passphrase; the session cookie stays on ``client``.
    """
    from notesmcp.credentials.master_key import read_existing
    from notesmcp.security.session import COOKIE_NAME, CSRF_HEADER, csrf_token

    master_key = read_existing()
    assert master_key, "no master key: set NOTESMCP_MASTER_KEY or run the server once"
    r = await client.post(
        f"{BASE_URL}/settings/login",
        data={"passphrase": master_key, "next": "/settings?tab=keys"},
        follow_redirects=False,
    )
    assert r.status_code == 303, f"login failed: {r.status_code} {r.text[:200]}"
    session = r.cookies.get(COOKIE_NAME)
    client.cookies.set(COOKIE_NAME, session or "")
    return {CSRF_HEADER: csrf_token(session, master_key=master_key)}


async def _mint(client: httpx.AsyncClient, owner: dict[str, str], label: str) -> str:
    """Mint an agent key as the owner; returns the full bearer token (shown only once)."""
    r = await client.post(
        f"{BASE_URL}/api/v1/settings/api-keys",
        json={"label": label, "scope": "write", "kind": "agent"},
        headers=owner,
    )
    assert r.status_code == 201, f"mint failed: {r.status_code} {r.text[:200]}"
    return str(r.json()["token"])


async def _owner(
    client: httpx.AsyncClient, owner: dict[str, str], method: str, path: str, body: Any
) -> None:
    """Make an owner's change to agent chats (``/api/v1/agent-chats`` + ``path``)."""
    r = await client.request(
        method, f"{BASE_URL}/api/v1/agent-chats{path}", json=body, headers=owner
    )
    assert r.status_code == 200, f"{method} {path} -> {r.status_code} {r.text[:200]}"


async def _post(
    client: httpx.AsyncClient, token: str, path: str, body: dict[str, Any]
) -> dict[str, Any]:
    r = await client.post(
        f"{BASE_URL}{path}",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=70.0,
    )
    assert r.status_code in (200, 201), f"{path} -> {r.status_code} {r.text[:300]}"
    return r.json()


async def main() -> None:
    async with httpx.AsyncClient() as client:
        # Health probe.
        r = await client.get(f"{BASE_URL}/healthz")
        assert r.status_code == 200, "server is not running"

        print("[demo] minting two API tokens (claude, codex)...")
        owner = await _sign_in(client)
        claude_token = await _mint(client, owner, "claude-demo")
        codex_token = await _mint(client, owner, "codex-demo")
        print(f"[demo]   claude: {claude_token[:20]}...")
        print(f"[demo]   codex:  {codex_token[:20]}...")

        # Both agents register their display names.
        print("[demo] both agents register...")
        claude_reg = await _post(
            client, claude_token, "/api/v1/messages/peers/me", {"display_name": "Claude"}
        )
        codex_reg = await _post(
            client, codex_token, "/api/v1/messages/peers/me", {"display_name": "Codex"}
        )
        claude_prefix = claude_reg["prefix"]
        codex_prefix = codex_reg["prefix"]
        print(f"[demo]   claude prefix = {claude_prefix}")
        print(f"[demo]   codex  prefix = {codex_prefix}")

        # Concurrent: Codex blocks on recv(wait_secs=10); Claude sends after 200ms.
        print("[demo] Codex parks on agent_recv(wait_secs=10)...")
        print("[demo] Claude sends a message 200ms later; the owner approves it...")

        async def _codex_wait() -> dict[str, Any]:
            return await _post(
                client,
                codex_token,
                "/api/v1/messages/receive",
                {"wait_secs": 10},
            )

        async def _claude_send() -> dict[str, Any]:
            await asyncio.sleep(0.2)
            sent = await _post(
                client,
                claude_token,
                "/api/v1/messages",
                {"to_prefix": codex_prefix, "body": "hi codex - claude here"},
            )
            # A new pair chat holds agents' messages for the owner: approve this one, then put
            # the chat on Auto so the reply goes straight through.
            assert sent["status"] == "waiting_for_approval", sent
            await _owner(client, owner, "POST", "/messages/approve", {"ids": [sent["id"]]})
            await _owner(client, owner, "PATCH", f"/{sent['chat_id']}", {"mode": "auto"})
            return sent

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
            client, codex_token, "/api/v1/messages/ack", {"message_ids": [msg["id"]]}
        )
        assert ack_result["acked"] == [msg["id"]], ack_result
        reply_result = await _post(
            client,
            codex_token,
            "/api/v1/messages",
            {
                "to_prefix": claude_prefix,
                "body": "hi back - codex here",
                "reply_to": msg["id"],
            },
        )
        print(f"[demo] [OK] reply id = {reply_result['id']}")

        # Claude polls for the reply (async - no wait).
        print("[demo] Claude polls inbox...")
        claude_inbox = await _post(
            client, claude_token, "/api/v1/messages/receive", {"wait_secs": 0}
        )
        reply = claude_inbox["messages"][0]
        assert reply["body"] == "hi back - codex here", reply
        assert reply["reply_to"] == msg["id"], reply
        assert reply["from_prefix"] == codex_prefix, reply
        print("[demo] [OK] Claude got reply, threaded to original")

        # Pagination history check.
        print("[demo] agent_list_messages history check...")
        history = await client.get(
            f"{BASE_URL}/api/v1/messages",
            params={"with_prefix": codex_prefix},
            headers={"Authorization": f"Bearer {claude_token}"},
        )
        assert history.status_code == 200, history.text
        rows = history.json()["items"]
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
