"""Apps connected through OAuth: each acts as an agent key made when the owner allowed it.

The key's secret is thrown away, so only the app's own tokens reach it, and every limit a key can
have (scope, projects, actions) is checked and stored by the same code as for any other key.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ulid import new_ulid
from notesmcp.security import api_keys as ak
from notesmcp.security.oauth import DatabaseAuthorizationStore, OAuthAddress, return_place
from notesmcp.services import api_keys as key_service

REQUEST_OVER = "This request is over. Start connecting again from the app."
OFF_REASON = (
    "Apps can sign in without a key once NotesMCP has a public https address with no path after it."
)
ALLOWLIST_NOTE = (
    "Only your allowed addresses and sites can reach NotesMCP, so an app on the web, such as "
    "claude.ai, cannot connect until its own are allowed too."
)


@dataclass(frozen=True, slots=True)
class ConnectedApp:
    id: str
    key: ak.APIKey
    limits: key_service.KeyLimitsView
    return_to: str
    created_at: str
    # False after the public address changed (the app's tokens name the old one) or when every
    # project it was limited to is gone.
    works: bool


def authorization_store(agg: AggregatorService, *, resource: str) -> DatabaseAuthorizationStore:
    """Where Veloce's authorization server keeps clients, codes and tokens for ``resource``."""
    return DatabaseAuthorizationStore(agg.cache, resource=resource, clock=agg.clock)


async def connect(
    agg: AggregatorService,
    *,
    client_id: str,
    redirect_uri: str,
    resource: str,
    label: str,
    scope: Literal["read", "write"],
    projects: Sequence[tuple[str, str]],
    action_groups: Sequence[str] | None,
    known_actions: frozenset[str],
) -> str:
    """Connect an app with these limits, replacing the connection it had; the connection's id."""
    connection_id = new_ulid()
    async with agg.cache.transaction():
        if await agg.cache.oauth.get_client(client_id) is None:
            raise NotFoundError(REQUEST_OVER)
        before = [c for c in await agg.cache.oauth.list_connections() if c.client_id == client_id]
        made = await key_service.mint(
            agg,
            label=label,
            scope=scope,
            expires_at=None,
            projects=projects,
            action_groups=action_groups,
            known_actions=known_actions,
        )
        await agg.cache.oauth.add_connection(
            id=connection_id,
            key_prefix=made.prefix,
            client_id=client_id,
            redirect_uri=redirect_uri,
            resource=resource,
            at=agg.clock(),
        )
        for old in before:
            await ak.revoke(agg.cache, prefix=old.key_prefix)
    return connection_id


async def get_last_key(agg: AggregatorService, client_id: str) -> ak.APIKey | None:
    """The key an app last had, ended or not: approving it again starts from its limits."""
    connection = await agg.cache.oauth.get_last_connection(client_id)
    if connection is None:
        return None
    keys = await ak.list_keys(agg.cache)
    return next((k for k in keys if k.prefix == connection.key_prefix), None)


async def list_apps(agg: AggregatorService, address: OAuthAddress | None) -> list[ConnectedApp]:
    """Every connected app, newest first."""
    connections = await agg.cache.oauth.list_connections()
    keys = {k.prefix: k for k in await ak.list_keys(agg.cache)}
    limits = await key_service.describe_limits(agg, [keys[c.key_prefix] for c in connections])
    return [
        ConnectedApp(
            id=c.id,
            key=keys[c.key_prefix],
            limits=limits[c.key_prefix],
            return_to=return_place(c.redirect_uri),
            created_at=c.created_at,
            works=address is not None
            and c.resource == address.resource
            and not keys[c.key_prefix].projects_gone,
        )
        for c in connections
    ]


async def disconnect(agg: AggregatorService, connection_id: str) -> None:
    """End a connected app: its next call and its next refresh are refused."""
    connection = await agg.cache.oauth.get_connection(connection_id)
    if connection is None or not await ak.revoke(agg.cache, prefix=connection.key_prefix):
        raise NotFoundError("connected app not found")


__all__ = [
    "ALLOWLIST_NOTE",
    "OFF_REASON",
    "REQUEST_OVER",
    "ConnectedApp",
    "authorization_store",
    "connect",
    "disconnect",
    "get_last_key",
    "list_apps",
]
