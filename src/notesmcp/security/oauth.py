"""OAuth sign-in for MCP clients: Veloce runs the protocol, this keeps its state in the database.

A connection is backed by an agent API key, so what an app may do is decided exactly as for a key.
"""

from __future__ import annotations

import hashlib
import logging
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

from veloce.contrib.mcp.authorization import AccessToken, AuthorizationCode, OAuthClient

from notesmcp.cache.oauth import (
    UNUSED_CONNECTION_KEPT,
    StoredClient,
    StoredCode,
    StoredToken,
)
from notesmcp.security.api_keys import APIKey, load_active, revoke
from notesmcp.security.scope import note_key_checked
from notesmcp.security.trust import is_loopback_host

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

SCOPES: Final = ("read", "write")
AUTHORIZE_PATH: Final = "/authorize"
REGISTER_PATH: Final = "/register"
RESOURCE_METADATA_PATH: Final = "/.well-known/oauth-protected-resource"
# Reached before anyone is signed in: each answers a client or asks for the sign-in itself.
TOKEN_PATH: Final = "/token"
PUBLIC_PATHS: Final[frozenset[str]] = frozenset(
    {
        AUTHORIZE_PATH,
        TOKEN_PATH,
        REGISTER_PATH,
        RESOURCE_METADATA_PATH,
        f"{RESOURCE_METADATA_PATH}/mcp",
        "/.well-known/oauth-authorization-server",
    }
)
_STAMP_EVERY: Final = timedelta(minutes=1)
_NAME_MAX: Final = 80


@dataclass(frozen=True, slots=True)
class OAuthAddress:
    """Where apps sign in and what their tokens are for, both from the saved public address."""

    issuer: str
    resource: str
    metadata_url: str


def oauth_address(public_url: str | None) -> OAuthAddress | None:
    """The addresses for ``public_url``; None unless it is https with no path of its own."""
    parts = urlsplit((public_url or "").strip())
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc:
        return None
    if parts.path.strip("/") or parts.query or parts.fragment:
        return None
    issuer = f"https://{parts.netloc}"
    return OAuthAddress(
        issuer=issuer,
        resource=f"{issuer}/mcp",
        metadata_url=f"{issuer}{RESOURCE_METADATA_PATH}/mcp",
    )


def return_place(redirect_uri: str) -> str:
    """Where the browser goes after the answer, in words the owner can check."""
    parts = urlsplit(redirect_uri)
    if parts.scheme not in {"http", "https"}:
        return f"an app on this device ({parts.scheme}:)"
    host = parts.hostname or ""
    if is_loopback_host(host):
        return "an app on the computer you are using"
    try:
        # Look-alike letters show as their xn-- form.
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host.encode("ascii", "backslashreplace").decode("ascii")


async def verify_access_token(
    cache: UnifiedCache, *, token: str, address: OAuthAddress
) -> APIKey | None:
    """The key an app's access token acts as; None when the token or that key no longer works."""
    epoch = cache.get_ownership_epoch()
    now = datetime.now(UTC)
    found = await cache.oauth.get_access_token(hashlib.sha256(token.encode()).hexdigest())
    if found is None or found.expires_at <= now or found.resource != address.resource:
        return None
    connection = await cache.oauth.get_connection(found.connection_id)
    key = await load_active(cache, connection.key_prefix) if connection is not None else None
    if key is None:
        return None
    if key.last_used_at is None or datetime.fromisoformat(key.last_used_at) < now - _STAMP_EVERY:
        try:
            await cache.stamp_api_key_used(key.prefix, now.isoformat())
        except Exception:
            # Best-effort, as for a Bearer key: a failed stamp must not refuse the call.
            logger.warning("oauth_last_used_failed", extra={"prefix": key.prefix}, exc_info=True)
    note_key_checked(epoch)
    return key


def _record(token: StoredToken) -> AccessToken:
    return AccessToken(
        client_id=token.client_id,
        subject=token.connection_id,
        scopes=frozenset(token.scopes),
        resource=token.resource,
        expires_at=token.expires_at.timestamp(),
        refresh_digest=token.refresh_digest,
        family_id=token.family_id,
    )


def _shown_name(name: str | None) -> str | None:
    """A registered name fit to show: one short line, without invisible or direction characters."""
    kept = "".join(c for c in name or "" if not unicodedata.category(c).startswith("C"))
    return kept.strip()[:_NAME_MAX] or None


def _connection_of(subject: str | None) -> str:
    if subject is None:
        raise ValueError("an OAuth code or token must name its connection")
    return subject


class DatabaseAuthorizationStore:
    """Veloce's ``AuthorizationStore`` over ``cache.oauth``; the subject is the connection's id."""

    def __init__(
        self, cache: UnifiedCache, *, resource: str, clock: Callable[[], datetime]
    ) -> None:
        self._cache = cache
        self._oauth = cache.oauth
        self._resource = resource
        self._clock = clock

    async def save_client(self, client: OAuthClient) -> None:
        await self._oauth.add_client(
            StoredClient(
                client_id=client.client_id,
                client_name=_shown_name(client.client_name),
                redirect_uris=client.redirect_uris,
                secret_digest=client.client_secret_digest,
                scopes=tuple(sorted(client.scopes)),
                grant_types=client.grant_types,
            ),
            at=self._clock(),
        )

    async def get_client(self, client_id: str) -> OAuthClient | None:
        found = await self._oauth.get_client(client_id)
        if found is None:
            return None
        return OAuthClient(
            client_id=found.client_id,
            redirect_uris=found.redirect_uris,
            client_secret_digest=found.secret_digest,
            client_name=found.client_name,
            scopes=frozenset(found.scopes),
            grant_types=found.grant_types,
        )

    async def save_code(self, code_digest: str, code: AuthorizationCode) -> None:
        await self._oauth.add_code(
            code_digest,
            StoredCode(
                connection_id=_connection_of(code.subject),
                client_id=code.client_id,
                redirect_uri=code.redirect_uri,
                code_challenge=code.code_challenge,
                scopes=tuple(sorted(code.scopes)),
                # Another server's ``resource`` was refused before; a missing one means this one.
                resource=self._resource,
                expires_at=datetime.fromtimestamp(code.expires_at, UTC),
            ),
        )

    async def take_code(self, code_digest: str) -> AuthorizationCode | None:
        code = await self._oauth.take_code(code_digest)
        if code is None:
            return None
        return AuthorizationCode(
            client_id=code.client_id,
            redirect_uri=code.redirect_uri,
            code_challenge=code.code_challenge,
            subject=code.connection_id,
            scopes=frozenset(code.scopes),
            resource=code.resource,
            expires_at=code.expires_at.timestamp(),
        )

    async def save_token(self, token_digest: str, token: AccessToken) -> None:
        await self._oauth.add_token(
            StoredToken(
                access_digest=token_digest,
                refresh_digest=token.refresh_digest,
                connection_id=_connection_of(token.subject),
                client_id=token.client_id,
                family_id=token.family_id,
                scopes=tuple(sorted(token.scopes)),
                resource=token.resource or self._resource,
                expires_at=datetime.fromtimestamp(token.expires_at, UTC),
            ),
            refresh_expires_at=self._clock() + UNUSED_CONNECTION_KEPT,
        )

    async def get_token(self, token_digest: str) -> AccessToken | None:
        found = await self._oauth.get_access_token(token_digest)
        return _record(found) if found is not None else None

    async def delete_token(self, token_digest: str) -> None:
        """Drop the access token only: its refresh token must still renew an expired one."""
        await self._oauth.delete_access_token(token_digest)

    async def take_refresh(self, refresh_digest: str) -> tuple[str, AccessToken] | None:
        found = await self._oauth.take_refresh(
            refresh_digest, resource=self._resource, at=self._clock()
        )
        return (found.access_digest, _record(found)) if found is not None else None

    async def family_of_spent_refresh(self, refresh_digest: str) -> str | None:
        return await self._oauth.get_spent_family(refresh_digest)

    async def revoke_family(self, family_id: str) -> int:
        """End the connection too: a refresh under way may still save a pair of its own."""
        async with self._cache.transaction():
            gone, prefixes = await self._oauth.delete_family(family_id)
            for prefix in prefixes:
                await revoke(self._cache, prefix=prefix)
        return gone


__all__ = [
    "AUTHORIZE_PATH",
    "PUBLIC_PATHS",
    "REGISTER_PATH",
    "RESOURCE_METADATA_PATH",
    "SCOPES",
    "TOKEN_PATH",
    "DatabaseAuthorizationStore",
    "OAuthAddress",
    "oauth_address",
    "return_place",
    "verify_access_token",
]
