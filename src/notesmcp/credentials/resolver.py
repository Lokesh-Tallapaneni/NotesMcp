"""Configured-wins credential resolver.

A value set outside the saved store wins: the server passes ``Settings.configured_credential``
(the environment read live, then ``.env``, then ``config.toml``); without it, only the
environment counts.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import TYPE_CHECKING

from notesmcp.core.errors import CredentialsUnreadableError

if TYPE_CHECKING:
    from notesmcp.credentials.schema import CredentialField, CredentialSchema
    from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)


Configured = Callable[[str], "str | None"]


async def resolve(
    field: CredentialField,
    *,
    source: str,
    store: CredentialStore,
    configured: Configured = os.environ.get,
) -> str | None:
    env_val = configured(field.env_var)
    if env_val:
        return env_val
    if store.is_locked:
        return None
    try:
        return await store.get(source, field.key)
    except CredentialsUnreadableError:
        logger.warning("saved_credential_unreadable", extra={"source": source, "field": field.key})
        return None


async def resolve_all(
    fields: tuple[CredentialField, ...],
    *,
    source: str,
    store: CredentialStore,
    configured: Configured = os.environ.get,
) -> dict[str, str | None]:
    """Resolve every field for a source. Returns {key: value_or_None}."""
    return {
        f.key: await resolve(f, source=source, store=store, configured=configured) for f in fields
    }


async def is_source_configured(
    schema: CredentialSchema,
    *,
    source: str,
    store: CredentialStore,
    configured: Configured = os.environ.get,
) -> bool:
    """All required fields resolve to non-None, non-empty values."""
    for f in schema.required_fields():
        v = await resolve(f, source=source, store=store, configured=configured)
        if not v:
            return False
    return True


__all__ = ["is_source_configured", "resolve", "resolve_all"]
