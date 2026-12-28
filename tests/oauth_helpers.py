"""Connect an app the way OAuth sign-in does, without the browser: for tests of what it may do."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from veloce.contrib.mcp.authorization import AccessToken, OAuthClient

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security import api_keys as ak
from notesmcp.security.oauth import DatabaseAuthorizationStore

PUBLIC_URL = "https://n.example"
RESOURCE = f"{PUBLIC_URL}/mcp"
METADATA_URL = f"{PUBLIC_URL}/.well-known/oauth-protected-resource/mcp"


async def connect_app(
    cache: UnifiedCache,
    *,
    scope: str = "write",
    projects: Sequence[tuple[str, str]] = (),
    actions: Sequence[str] | None = None,
    resource: str = RESOURCE,
    lasts: timedelta = timedelta(hours=1),
) -> tuple[str, str]:
    """A connected app's key prefix and a working access token."""
    now = datetime.now(UTC)
    store = DatabaseAuthorizationStore(cache, resource=resource, clock=lambda: now)
    client_id, connection_id, token = (secrets.token_urlsafe(8) for _ in range(3))
    await store.save_client(
        OAuthClient(
            client_id=client_id, redirect_uris=("https://claude.ai/cb",), client_name="Claude"
        )
    )
    key = await ak.mint(cache, label="Claude", scope=scope, projects=projects, actions=actions)
    await cache.oauth.add_connection(
        id=connection_id,
        key_prefix=key.prefix,
        client_id=client_id,
        redirect_uri="https://claude.ai/cb",
        resource=resource,
        at=now,
    )
    await store.save_token(
        hashlib.sha256(token.encode()).hexdigest(),
        AccessToken(
            client_id=client_id,
            subject=connection_id,
            scopes=frozenset({"read", scope}),
            resource=resource,
            expires_at=(now + lasts).timestamp(),
            refresh_digest=hashlib.sha256(f"r-{token}".encode()).hexdigest(),
        ),
    )
    return key.prefix, token
