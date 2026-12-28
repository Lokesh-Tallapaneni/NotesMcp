"""The two ways a caller of /mcp proves who it is, for tests that hold both to the same limits."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Literal

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security import api_keys as ak
from notesmcp.security.oauth import oauth_address, verify_access_token
from tests.oauth_helpers import PUBLIC_URL, connect_app

SignInKind = Literal["bearer", "oauth"]
KINDS: tuple[SignInKind, ...] = ("bearer", "oauth")


async def sign_in_token(
    cache: UnifiedCache,
    kind: SignInKind,
    *,
    scope: str = "write",
    projects: Sequence[tuple[str, str]] = (),
    actions: Collection[str] | None = None,
) -> str:
    """A token of ``kind`` with these limits."""
    held = None if actions is None else sorted(actions)
    if kind == "oauth":
        _, token = await connect_app(cache, scope=scope, projects=projects, actions=held)
        return token
    minted = await ak.mint(cache, label="Claude", scope=scope, projects=projects, actions=held)
    return minted.token


async def key_of(cache: UnifiedCache, token: str) -> ak.APIKey:
    """The key the gate would act as for ``token``."""
    if ak.parse_token(token) is not None:
        key = await ak.verify(cache, token=token)
    else:
        address = oauth_address(PUBLIC_URL)
        assert address is not None
        key = await verify_access_token(cache, token=token, address=address)
    assert key is not None
    return key
