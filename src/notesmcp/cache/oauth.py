"""Apps connected through OAuth: clients, connections, codes and tokens, as ``cache.oauth``.

Everything secret arrives here as a digest. A token counts only while the key behind its connection
is unrevoked, so revoking that key ends every token at once.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from notesmcp.cache._host import CacheRepository
from notesmcp.cache._protocols import writes

# Anyone may register a client, so the ones no owner approved are bounded and short-lived.
UNUSED_CLIENTS_MAX: Final[int] = 200
UNUSED_CONNECTION_KEPT: Final = timedelta(days=90)
_UNUSED_CLIENT_KEPT: Final = timedelta(hours=24)
# An approved app collects its tokens within seconds; one that has none by now never will.
_UNFINISHED_KEPT: Final = timedelta(minutes=10)
# Settings lists a revoked key this long and needs to know until then that it was an app's.
_ENDED_KEPT: Final = timedelta(days=30)

_IN_USE = "k.revoked_at IS NULL"
_LIVE = (
    "JOIN oauth_connections c ON c.id = t.connection_id "
    "JOIN api_keys k ON k.prefix = c.key_prefix AND " + _IN_USE
)


@dataclass(frozen=True, slots=True)
class StoredClient:
    client_id: str
    client_name: str | None
    redirect_uris: tuple[str, ...]
    secret_digest: str | None
    scopes: tuple[str, ...]
    grant_types: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StoredConnection:
    id: str
    key_prefix: str
    client_id: str
    resource: str
    created_at: str
    # The return address the owner approved.
    redirect_uri: str


@dataclass(frozen=True, slots=True)
class StoredCode:
    connection_id: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    scopes: tuple[str, ...]
    resource: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class StoredToken:
    """An access token and the refresh token issued with it."""

    access_digest: str
    refresh_digest: str | None
    connection_id: str
    client_id: str
    family_id: str
    scopes: tuple[str, ...]
    resource: str
    expires_at: datetime


def _iso(at: datetime) -> str:
    # Fixed width, so times compare correctly as text.
    return at.astimezone(UTC).isoformat(timespec="microseconds")


def _token(row: Any) -> StoredToken:
    return StoredToken(
        access_digest=str(row["access_digest"]),
        refresh_digest=row["refresh_digest"],
        connection_id=str(row["connection_id"]),
        client_id=str(row["client_id"]),
        family_id=str(row["family_id"]),
        scopes=tuple(json.loads(row["scopes"])),
        resource=str(row["resource"]),
        expires_at=datetime.fromisoformat(row["access_expires_at"]),
    )


class OAuthStore(CacheRepository):
    """Every query over OAuth clients, connections, codes and tokens."""

    # --- clients ---

    @writes
    async def add_client(self, client: StoredClient, *, at: datetime) -> None:
        """Save a registration, dropping the oldest ones nobody approved beyond the cap."""
        await self._db.execute(
            "INSERT INTO oauth_clients (client_id, client_name, redirect_uris, secret_digest, "
            "scopes, grant_types, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                client.client_id,
                client.client_name,
                json.dumps(client.redirect_uris),
                client.secret_digest,
                json.dumps(client.scopes),
                json.dumps(client.grant_types),
                _iso(at),
            ),
        )
        await self._db.execute(
            "DELETE FROM oauth_clients WHERE client_id IN (SELECT o.client_id FROM oauth_clients o "
            "WHERE NOT EXISTS (SELECT 1 FROM oauth_connections c WHERE c.client_id = o.client_id) "
            "AND (SELECT COUNT(*) FROM oauth_clients n WHERE n.created_at > o.created_at "
            "AND NOT EXISTS (SELECT 1 FROM oauth_connections c WHERE c.client_id = n.client_id)"
            ") >= ?)",
            (UNUSED_CLIENTS_MAX,),
        )

    async def get_client(self, client_id: str) -> StoredClient | None:
        row = await self._db.fetch_one(
            "SELECT * FROM oauth_clients WHERE client_id = ?", (client_id,)
        )
        if row is None:
            return None
        return StoredClient(
            client_id=str(row["client_id"]),
            client_name=row["client_name"],
            redirect_uris=tuple(json.loads(row["redirect_uris"])),
            secret_digest=row["secret_digest"],
            scopes=tuple(json.loads(row["scopes"])),
            grant_types=tuple(json.loads(row["grant_types"])),
        )

    # --- connections ---

    @writes
    async def add_connection(
        self,
        *,
        id: str,
        key_prefix: str,
        client_id: str,
        redirect_uri: str,
        resource: str,
        at: datetime,
    ) -> None:
        await self._db.execute(
            "INSERT INTO oauth_connections (id, key_prefix, client_id, redirect_uri, "
            "resource, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (id, key_prefix, client_id, redirect_uri, resource, _iso(at)),
        )

    async def get_connection(self, connection_id: str) -> StoredConnection | None:
        """The connection while its key is unrevoked."""
        found = await self._list_connections(f"WHERE {_IN_USE} AND c.id = ?", (connection_id,))
        return found[0] if found else None

    async def list_connections(self) -> list[StoredConnection]:
        """Connections whose key is unrevoked, newest first."""
        return await self._list_connections(f"WHERE {_IN_USE}", ())

    async def get_last_connection(self, client_id: str) -> StoredConnection | None:
        """The client's newest connection, an ended one included."""
        found = await self._list_connections("WHERE c.client_id = ?", (client_id,))
        return found[0] if found else None

    async def _list_connections(
        self, where: str, params: tuple[str, ...]
    ) -> list[StoredConnection]:
        rows = await self._db.fetch_all(
            "SELECT c.* FROM oauth_connections c "
            f"JOIN api_keys k ON k.prefix = c.key_prefix {where} "
            "ORDER BY c.created_at DESC, c.id DESC",
            params,
        )
        return [
            StoredConnection(
                id=str(r["id"]),
                key_prefix=str(r["key_prefix"]),
                client_id=str(r["client_id"]),
                resource=str(r["resource"]),
                created_at=str(r["created_at"]),
                redirect_uri=str(r["redirect_uri"]),
            )
            for r in rows
        ]

    async def list_connection_prefixes(self) -> set[str]:
        """The key prefixes that belong to connections, revoked ones included."""
        rows = await self._db.fetch_all("SELECT key_prefix FROM oauth_connections")
        return {str(r["key_prefix"]) for r in rows}

    # --- codes ---

    @writes
    async def add_code(self, digest: str, code: StoredCode) -> None:
        await self._db.execute(
            "INSERT INTO oauth_codes (digest, connection_id, client_id, redirect_uri, "
            "code_challenge, scopes, resource, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                digest,
                code.connection_id,
                code.client_id,
                code.redirect_uri,
                code.code_challenge,
                json.dumps(code.scopes),
                code.resource,
                _iso(code.expires_at),
            ),
        )

    @writes
    async def take_code(self, digest: str) -> StoredCode | None:
        """Return and delete a code: only the caller whose delete lands gets it."""
        row = await self._db.fetch_one("SELECT * FROM oauth_codes WHERE digest = ?", (digest,))
        if row is None:
            return None
        if not await self._db.execute("DELETE FROM oauth_codes WHERE digest = ?", (digest,)):
            return None
        return StoredCode(
            connection_id=str(row["connection_id"]),
            client_id=str(row["client_id"]),
            redirect_uri=str(row["redirect_uri"]),
            code_challenge=str(row["code_challenge"]),
            scopes=tuple(json.loads(row["scopes"])),
            resource=str(row["resource"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
        )

    # --- tokens ---

    @writes
    async def add_token(self, token: StoredToken, *, refresh_expires_at: datetime) -> None:
        """Save an access token and, as a row of its own, the refresh token issued with it."""
        rows = [(token.access_digest, "access", _iso(token.expires_at))]
        if token.refresh_digest is not None:
            rows.append((token.refresh_digest, "refresh", _iso(refresh_expires_at)))
        await self._db.executemany(
            "INSERT INTO oauth_tokens (digest, kind, access_digest, refresh_digest, connection_id, "
            "client_id, family_id, scopes, resource, access_expires_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    digest,
                    kind,
                    token.access_digest,
                    token.refresh_digest,
                    token.connection_id,
                    token.client_id,
                    token.family_id,
                    json.dumps(token.scopes),
                    token.resource,
                    _iso(token.expires_at),
                    expires_at,
                )
                for digest, kind, expires_at in rows
            ],
        )

    async def get_access_token(self, digest: str) -> StoredToken | None:
        row = await self._db.fetch_one(
            f"SELECT t.* FROM oauth_tokens t {_LIVE} WHERE t.digest = ? AND t.kind = 'access'",
            (digest,),
        )
        return _token(row) if row is not None else None

    @writes
    async def delete_access_token(self, digest: str) -> None:
        await self._db.execute(
            "DELETE FROM oauth_tokens WHERE digest = ? AND kind = 'access'", (digest,)
        )

    @writes
    async def take_refresh(self, digest: str, *, resource: str, at: datetime) -> StoredToken | None:
        """Spend a refresh token once, ending the access token issued with it."""
        row = await self._db.fetch_one(
            f"SELECT t.* FROM oauth_tokens t {_LIVE} WHERE t.digest = ? AND t.kind = 'refresh' "
            "AND t.spent_at IS NULL AND t.resource = ? AND t.expires_at > ?",
            (digest, resource, _iso(at)),
        )
        if row is None:
            return None
        spent = await self._db.execute(
            "UPDATE oauth_tokens SET spent_at = ? WHERE digest = ? AND spent_at IS NULL",
            (_iso(at), digest),
        )
        if not spent:
            return None
        token = _token(row)
        await self.delete_access_token(token.access_digest)
        return token

    async def get_spent_family(self, digest: str) -> str | None:
        """The family of a refresh token that was already spent; None for any other."""
        row = await self._db.fetch_one(
            "SELECT family_id FROM oauth_tokens WHERE digest = ? AND spent_at IS NOT NULL",
            (digest,),
        )
        return str(row["family_id"]) if row is not None else None

    @writes
    async def delete_family(self, family_id: str) -> tuple[int, list[str]]:
        """Delete a family's tokens: how many, and the prefixes of the keys they acted as."""
        rows = await self._db.fetch_all(
            "SELECT DISTINCT c.key_prefix FROM oauth_connections c "
            "JOIN oauth_tokens t ON t.connection_id = c.id WHERE t.family_id = ?",
            (family_id,),
        )
        gone = await self._db.execute("DELETE FROM oauth_tokens WHERE family_id = ?", (family_id,))
        return gone, [str(r["key_prefix"]) for r in rows]

    # --- clean-up ---

    @writes
    async def purge(self, now: datetime) -> list[str]:
        """Drop what can no longer be used; the prefixes of keys whose connection ended with it."""
        await self._db.execute("DELETE FROM oauth_codes WHERE expires_at <= ?", (_iso(now),))
        await self._db.execute(
            "DELETE FROM oauth_tokens WHERE expires_at <= ? OR connection_id IN "
            "(SELECT c.id FROM oauth_connections c JOIN api_keys k ON k.prefix = c.key_prefix "
            "WHERE k.revoked_at IS NOT NULL)",
            (_iso(now),),
        )
        ended = await self._db.fetch_all(
            "SELECT c.key_prefix FROM oauth_connections c "
            "JOIN api_keys k ON k.prefix = c.key_prefix AND k.revoked_at IS NULL "
            "WHERE c.created_at <= ? "
            "AND NOT EXISTS (SELECT 1 FROM oauth_tokens t WHERE t.connection_id = c.id)",
            (_iso(now - _UNFINISHED_KEPT),),
        )
        prefixes = [str(r["key_prefix"]) for r in ended]
        for prefix in prefixes:
            await self._db.execute(
                "UPDATE api_keys SET revoked_at = ? WHERE prefix = ?", (now.isoformat(), prefix)
            )
        await self._db.execute(
            "DELETE FROM oauth_connections WHERE key_prefix IN "
            "(SELECT prefix FROM api_keys WHERE revoked_at IS NOT NULL AND revoked_at <= ?)",
            ((now - _ENDED_KEPT).astimezone(UTC).isoformat(),),
        )
        await self._db.execute(
            "DELETE FROM oauth_clients WHERE created_at <= ? AND NOT EXISTS "
            "(SELECT 1 FROM oauth_connections c WHERE c.client_id = oauth_clients.client_id)",
            (_iso(now - _UNUSED_CLIENT_KEPT),),
        )
        return prefixes


__all__ = [
    "UNUSED_CLIENTS_MAX",
    "UNUSED_CONNECTION_KEPT",
    "OAuthStore",
    "StoredClient",
    "StoredCode",
    "StoredConnection",
    "StoredToken",
]
