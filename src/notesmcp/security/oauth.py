"""OAuth sign-in for MCP clients: Veloce runs the protocol, this keeps its state in the database.

A connection is backed by an agent API key, so what an app may do is decided exactly as for a key.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from veloce.contrib.mcp.authorization import AccessToken, AuthorizationCode, OAuthClient

from notesmcp.cache.oauth import (
    UNUSED_CONNECTION_KEPT,
    StoredClient,
    StoredCode,
    StoredToken,
)

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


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


def _connection_of(subject: str | None) -> str:
    if subject is None:
        raise ValueError("an OAuth code or token must name its connection")
    return subject


class DatabaseAuthorizationStore:
    """Veloce's ``AuthorizationStore`` over ``cache.oauth``; the subject is the connection's id."""

    def __init__(
        self, cache: UnifiedCache, *, resource: str, clock: Callable[[], datetime]
    ) -> None:
        self._oauth = cache.oauth
        self._resource = resource
        self._clock = clock

    async def save_client(self, client: OAuthClient) -> None:
        await self._oauth.add_client(
            StoredClient(
                client_id=client.client_id,
                client_name=client.client_name,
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
                # A client may leave ``resource`` out; there is only this one server to mean.
                resource=code.resource or self._resource,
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
        found = await self._oauth.take_refresh(refresh_digest, at=self._clock())
        return (found.access_digest, _record(found)) if found is not None else None

    async def family_of_spent_refresh(self, refresh_digest: str) -> str | None:
        return await self._oauth.get_spent_family(refresh_digest)

    async def revoke_family(self, family_id: str) -> int:
        return await self._oauth.delete_family(family_id)


__all__ = ["DatabaseAuthorizationStore"]
