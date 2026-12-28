"""API keys for header-authenticated access to ``/api/*`` routes.

Wire format: ``nmcp_<prefix>.<secret>``. ``prefix`` is an 8-char urlsafe-base64
slice (~48 bits) used for fast lookup; ``secret`` is a 43-char urlsafe-base64
string carrying 32 bytes (~256 bits) of entropy. The dot separator is chosen
because it is NOT in the urlsafe-base64 alphabet, so the prefix/secret split
is unambiguous regardless of which characters ``secrets.token_urlsafe``
produces. The full token is shown to the operator exactly once at mint time
and **never** stored — only ``sha256(secret)`` lands in the ``api_keys``
table.

Verification is timing-safe via ``hmac.compare_digest``. A revoked key (or a
key with no row at all) returns ``None`` from ``verify`` so the caller can
distinguish "no auth header" from "wrong header" uniformly as 401.

A typical flow:

    1. Operator visits ``/settings/security/api-keys`` and posts a label.
    2. ``mint()`` generates prefix + secret, persists ``sha256(secret)``,
       returns the one-shot ``(prefix, secret, full_token)`` triple.
    3. UI shows the full token once with a copy button.
    4. The MCP client / cURL / fetch sends
       ``Authorization: Bearer nmcp_<prefix>.<secret>`` on every
       ``/api/...`` request.
    5. Middleware parses the header, looks up the row by prefix, compares
       hashes, stamps ``last_used_at``, lets the request through.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
import weakref
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.fence import Fence
from notesmcp.security.scope import KINDS, Actor, note_key_checked

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

_TOKEN_PREFIX: Final[str] = "nmcp_"
# 8 urlsafe-base64 chars carry 48 bits of entropy, plenty for distinguishing
# rows in the lookup; the per-key secret carries the real entropy.
_PREFIX_LEN: Final[int] = 8
# 32 bytes → 43-char urlsafe-base64.
_SECRET_BYTES: Final[int] = 32
# Separator between prefix and secret in the wire token. A dot is used
# because urlsafe-base64 secrets can themselves contain underscores, which
# would make the prefix/secret split ambiguous if we reused "_" here.
_SEP: Final[str] = "."


@dataclass(frozen=True, slots=True)
class APIKey:
    """Public-facing view of a minted API key (without the secret)."""

    prefix: str
    label: str
    created_at: str
    last_used_at: str | None
    revoked_at: str | None
    scope: str = "admin"
    expires_at: str | None = None
    kind: str = "agent"
    # The projects this key is fenced to, as (project_id, "read" | "write"); empty: no fence.
    projects: tuple[tuple[str, str], ...] = ()
    # The tool and route names this key may use; None: everything its scope allows.
    actions: tuple[str, ...] | None = None
    # What the phone using this key calls itself; None for other keys and until it says.
    device_name: str | None = None
    # Every project it was fenced to is gone, so it is refused until it is limited again.
    projects_gone: bool = False

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= _now_iso()

    @property
    def is_fenced(self) -> bool:
        return bool(self.projects)


@dataclass(frozen=True, slots=True)
class MintedKey:
    """Returned only at mint time — secret visible exactly once."""

    prefix: str
    secret: str
    label: str
    token: str  # convenience: prefix joined with secret in wire format


def _hash_secret(secret: str) -> bytes:
    return hashlib.sha256(secret.encode("utf-8")).digest()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


# In-process TTL cache for verified tokens — bounds the per-request DB
# cost of api-key auth. The 600 req/min default rate limit would otherwise
# translate to 600 DB point-lookups per client per minute per key just
# for auth, hammering the Postgres pool. Keyed on sha256(secret) bytes so
# a submitted-wrong-secret request never cache-hits a different key's
# APIKey. One cache per database; revoke() clears it and bumps its generation, so a
# verify() that read the row before the revoke cannot put it back afterwards. An entry also keeps
# the database's ownership epoch: after a Postgres handoff and take-back the server that held the
# database meanwhile may have revoked or narrowed the key, so the row is read again.
_VERIFY_TTL_SECS: Final[float] = 60.0
_VERIFY_CACHE_MAX: Final[int] = 4096


@dataclass(slots=True)
class _VerifyCache:
    entries: dict[bytes, tuple[APIKey, float, int]] = field(default_factory=dict)
    generation: int = 0

    def store(
        self, secret_hash: bytes, key: APIKey, until: float, *, generation: int, epoch: int
    ) -> None:
        if generation != self.generation:
            return
        if len(self.entries) >= _VERIFY_CACHE_MAX:
            # Approximate LRU: dicts keep insertion order, so drop the oldest half.
            for old_key in list(self.entries)[: len(self.entries) - _VERIFY_CACHE_MAX // 2]:
                self.entries.pop(old_key, None)
        self.entries[secret_hash] = (key, until, epoch)

    def clear(self) -> None:
        self.entries.clear()
        self.generation += 1


_VERIFY_CACHES: weakref.WeakKeyDictionary[UnifiedCache, _VerifyCache] = weakref.WeakKeyDictionary()


def _verify_cache(cache: UnifiedCache) -> _VerifyCache:
    found = _VERIFY_CACHES.get(cache)
    if found is None:
        found = _VERIFY_CACHES[cache] = _VerifyCache()
    return found


def clear_verify_cache(cache: UnifiedCache | None = None) -> None:
    """Drop cached verifications for ``cache`` (every database when None)."""
    targets = [_verify_cache(cache)] if cache is not None else list(_VERIFY_CACHES.values())
    for target in targets:
        target.clear()


def parse_token(raw: str) -> tuple[str, str] | None:
    """Split a wire token into ``(prefix, secret)`` or return ``None``.

    Accepts both raw ``nmcp_<prefix>.<secret>`` and the
    ``Bearer nmcp_<prefix>.<secret>`` form. Anything that fails the
    structural check returns ``None`` so the caller can treat any failure
    uniformly.
    """
    if raw is None:
        return None
    candidate = raw.strip()
    if candidate.lower().startswith("bearer "):
        candidate = candidate[7:].strip()
    if not candidate.startswith(_TOKEN_PREFIX):
        return None
    body = candidate[len(_TOKEN_PREFIX) :]
    sep_idx = body.find(_SEP)
    if sep_idx <= 0 or sep_idx == len(body) - 1:
        return None
    prefix = body[:sep_idx]
    secret = body[sep_idx + 1 :]
    if len(prefix) != _PREFIX_LEN or not prefix or not secret:
        return None
    return prefix, secret


async def mint(
    cache: UnifiedCache,
    *,
    label: str,
    scope: str = "write",
    expires_at: datetime | None = None,
    kind: str = "agent",
    projects: Sequence[tuple[str, str]] = (),
    actions: Sequence[str] | None = None,
    known_actions: frozenset[str] | None = None,
) -> MintedKey:
    """Generate and persist a new key. Returns the secret exactly once.

    ``scope`` is ``read`` (queries only), ``write`` (also create/edit/message) or ``admin``
    (also sync and source management). ``expires_at`` makes the key stop working at that time.
    ``kind`` is ``agent`` (an AI tool; its changes wait for review) or ``person`` (an app the
    owner uses, treated like the dashboard). ``projects`` fences an agent key to those projects
    and their sub-projects; ``actions`` limits it to those tool names (checked against
    ``known_actions`` when given).
    """
    if not label or not label.strip():
        raise ValidationError(field="label", reason="must be non-empty")
    if scope not in {"read", "write", "admin"}:
        raise ValidationError(field="scope", reason=f"must be read, write or admin (got {scope!r})")
    if kind not in KINDS:
        raise ValidationError(field="kind", reason=f"must be agent or person (got {kind!r})")
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise ValidationError(field="expires_at", reason="must be in the future")
    fence = await _checked_fence(cache, scope=scope, kind=kind, projects=projects)
    actions_json = _checked_actions(kind=kind, scope=scope, actions=actions, known=known_actions)
    label = label.strip()
    # Prefix has its own 48-bit entropy so collisions are negligible; retry
    # at the SQL layer if one ever fires.
    prefix = secrets.token_urlsafe(_PREFIX_LEN)[:_PREFIX_LEN]
    secret = secrets.token_urlsafe(_SECRET_BYTES)
    secret_hash = _hash_secret(secret)
    await cache.insert_api_key(
        prefix=prefix,
        secret_sha256=secret_hash,
        label=label,
        created_at=_now_iso(),
        scope=scope,
        expires_at=expires_at.astimezone(UTC).isoformat() if expires_at else None,
        kind=kind,
        projects=fence,
        actions_json=actions_json,
    )
    token = f"{_TOKEN_PREFIX}{prefix}{_SEP}{secret}"
    logger.info(
        "api_key_minted",
        extra={
            "prefix": prefix,
            "label": label,
            "scope": scope,
            "kind": kind,
            "fenced_projects": len(fence),
            "actions": None if actions_json is None else len(json.loads(actions_json)),
        },
    )
    return MintedKey(prefix=prefix, secret=secret, label=label, token=token)


async def verify(cache: UnifiedCache, *, token: str) -> APIKey | None:
    """Validate a wire token and return its public view, or ``None``.

    On success the row's ``last_used_at`` is stamped. Constant-time hash
    comparison is the load-bearing security property.

    Cache-hit fast path skips the DB entirely (see _VerifyCache); revoke() clears that cache.
    last_used_at only stamps on a cache miss (accurate to within one TTL window, plenty for
    the "when was this key last used" question the UI answers).
    """
    parsed = parse_token(token)
    if parsed is None:
        return None
    prefix, secret = parsed
    secret_hash = _hash_secret(secret)

    now_mono = time.monotonic()
    verify_cache = _verify_cache(cache)
    generation = verify_cache.generation
    epoch = cache.get_ownership_epoch()
    # A server that handed its database over trusts no cached check, old or new: the replacement
    # may revoke or narrow a key at any moment, and only the database says so.
    fresh_only = not cache.is_writable()
    cached = None if fresh_only else verify_cache.entries.get(secret_hash)
    if cached is not None and cached[1] > now_mono and cached[2] == epoch:
        if cached[0].is_expired:
            return None
        note_key_checked(epoch)
        return cached[0]

    row = await cache.get_active_api_key(prefix)
    if row is None:
        return None
    if not hmac.compare_digest(bytes(row["secret_sha256"]), secret_hash):
        return None
    if _is_over(row):
        return None
    # Stamp last_used_at. Best-effort; a failure here shouldn't deny access.
    now = _now_iso()
    try:
        await cache.stamp_api_key_used(prefix, now)
    except Exception:
        # exc_info=True so the root cause survives the best-effort swallow.
        logger.warning("api_key_last_used_update_failed", extra={"prefix": prefix}, exc_info=True)
    if row["replaces"]:
        await _finish_handover(cache, prefix, now)
    key = await _with_fence(cache, {**row, "last_used_at": now})
    if key is None:
        return None
    if not fresh_only:
        verify_cache.store(
            secret_hash, key, now_mono + _VERIFY_TTL_SECS, generation=generation, epoch=epoch
        )
    note_key_checked(epoch)
    return key


async def load_active(cache: UnifiedCache, prefix: str) -> APIKey | None:
    """The key with ``prefix`` as ``verify`` would return it, for a caller proven another way
    (an OAuth token); None when it is revoked, expired, or its projects are gone."""
    row = await cache.get_active_api_key(prefix)
    if row is None or _is_over(row):
        return None
    return await _with_fence(cache, row)


def _is_over(row: dict[str, Any]) -> bool:
    return row["expires_at"] is not None and str(row["expires_at"]) <= _now_iso()


async def _with_fence(cache: UnifiedCache, row: dict[str, Any]) -> APIKey | None:
    prefix = str(row["prefix"])
    fences = await cache.list_api_key_projects([prefix])
    if row["fenced"] and not fences.get(prefix):
        # Every project it was fenced to is gone: refuse rather than fall back to no fence.
        return None
    return _key_from_row(row, fences.get(prefix, ()))


async def _finish_handover(cache: UnifiedCache, prefix: str, now: str) -> None:
    """A replacement key's first use turns off the key it replaces. Best-effort: a failure
    leaves the handover in place, and the next uncached request tries again."""
    try:
        old = await cache.mark_api_key_handed_over(prefix, now)
    except Exception:
        logger.warning("api_key_handover_failed", extra={"prefix": prefix}, exc_info=True)
        return
    if old is not None:
        clear_verify_cache(cache)
        logger.info("api_key_replaced", extra={"prefix": prefix, "replaced": old})


async def list_keys(cache: UnifiedCache, *, revoked_since: str | None = None) -> list[APIKey]:
    """Every minted key (active + revoked), or with ``revoked_since`` none revoked before it."""
    rows = await cache.list_api_keys(revoked_since=revoked_since)
    fences = await cache.list_api_key_projects([str(r["prefix"]) for r in rows])
    return [_key_from_row(r, fences.get(str(r["prefix"]), ())) for r in rows]


async def set_fence(
    cache: UnifiedCache,
    prefix: str,
    *,
    projects: Sequence[tuple[str, str]],
    actions: Sequence[str] | None,
    known_actions: frozenset[str] | None = None,
) -> APIKey:
    """Replace an active key's project fence and action list; takes effect on its next call.

    A key waiting to replace this one gets the same limits, or is revoked when it is a person's,
    which cannot be limited: either would otherwise bring back what was just taken away.
    """
    key = next((k for k in await list_keys(cache) if k.prefix == prefix and not k.revoked_at), None)
    if key is None:
        raise NotFoundError(f"no active API key {prefix}")
    fence = await _checked_fence(cache, scope=key.scope, kind=key.kind, projects=projects)
    actions_json = _checked_actions(
        kind=key.kind, scope=key.scope, actions=actions, known=known_actions
    )
    async with cache.transaction():
        await cache.set_api_key_limits(prefix, fence, actions_json)
        for waiting in await cache.list_api_key_handovers_to(prefix):
            successor = await cache.get_active_api_key(waiting)
            if successor is None:
                continue
            if successor["kind"] == key.kind:
                await cache.set_api_key_limits(waiting, fence, actions_json)
            elif fence or actions_json is not None:
                await cache.mark_api_key_revoked(waiting, _now_iso())
    clear_verify_cache(cache)
    logger.info("api_key_fence_set", extra={"prefix": prefix, "fenced_projects": len(fence)})
    return next(k for k in await list_keys(cache) if k.prefix == prefix)


async def revoke(cache: UnifiedCache, *, prefix: str) -> bool:
    """Mark a key as revoked so it stops authenticating. Returns False on miss."""
    if not prefix:
        return False
    affected = await cache.mark_api_key_revoked(prefix, _now_iso())
    if affected:
        # Whole-cache clear: entries are keyed on secret_hash and only the prefix is known here.
        clear_verify_cache(cache)
        logger.info("api_key_revoked", extra={"prefix": prefix})
    return affected


async def revoke_if_unused(cache: UnifiedCache, *, prefix: str) -> bool:
    """Revoke a key only if it was never used, checked in the same write; whether it was."""
    revoked = await cache.mark_api_key_revoked_if_unused(prefix, _now_iso())
    if revoked:
        clear_verify_cache(cache)
        logger.info("api_key_revoked_unused", extra={"prefix": prefix})
    return revoked


async def expand_fence(cache: UnifiedCache, roots: Sequence[tuple[str, str]]) -> Fence:
    """The fence a key's root projects give today, sub-projects created since included."""
    tree = await cache.list_project_descendants([pid for pid, _ in roots])
    read: set[str] = set()
    write: set[str] = set()
    for project_id, access in roots:
        read |= tree.get(project_id, frozenset())
        if access == "write":
            write |= tree.get(project_id, frozenset())
    return Fence(roots=tuple(roots), read=frozenset(read), write=frozenset(write))


async def key_fence(cache: UnifiedCache, prefix: str) -> Fence | None:
    """The fence key ``prefix`` reads within today, or None when it is not fenced. One
    whose projects are all gone gives an empty fence: it reads nothing."""
    if not await cache.is_api_key_fenced(prefix):
        return None
    roots = (await cache.list_api_key_projects([prefix])).get(prefix, ())
    return await expand_fence(cache, roots)


async def key_actor(cache: UnifiedCache, key: APIKey) -> Actor:
    """The caller a verified key acts as for one call, its fence worked out for that call."""
    return Actor(
        prefix=key.prefix,
        label=key.label,
        scope=key.scope,
        kind=key.kind,
        fence=await expand_fence(cache, key.projects) if key.is_fenced else None,
        actions=frozenset(key.actions) if key.actions is not None else None,
    )


def _key_from_row(row: dict[str, Any], projects: Sequence[tuple[str, str]]) -> APIKey:
    actions = row.get("actions")
    return APIKey(
        prefix=str(row["prefix"]),
        label=str(row["label"]),
        created_at=str(row["created_at"]),
        last_used_at=str(row["last_used_at"]) if row["last_used_at"] else None,
        revoked_at=str(row["revoked_at"]) if row["revoked_at"] else None,
        scope=str(row["scope"]),
        expires_at=str(row["expires_at"]) if row["expires_at"] else None,
        kind=str(row["kind"]),
        projects=tuple(projects),
        actions=None if actions is None else tuple(json.loads(str(actions))),
        device_name=str(row["device_name"]) if row.get("device_name") else None,
        projects_gone=bool(row.get("fenced")) and not projects,
    )


def _limits_allowed(*, kind: str, scope: str, field: str) -> None:
    if kind != "agent":
        raise ValidationError(field=field, reason="only an agent key can be limited")
    if scope == "admin":
        raise ValidationError(field=field, reason="an admin key cannot be limited")


async def _checked_fence(
    cache: UnifiedCache, *, scope: str, kind: str, projects: Sequence[tuple[str, str]]
) -> tuple[tuple[str, str], ...]:
    """The fence as stored, after refusing what the key could not use."""
    if not projects:
        return ()
    _limits_allowed(kind=kind, scope=scope, field="projects")
    fence: dict[str, str] = {}
    for project_id, access in projects:
        if access not in {"read", "write"}:
            raise ValidationError(
                field="projects", reason=f"access must be read or write ({access!r})"
            )
        if access == "write" and scope == "read":
            raise ValidationError(field="projects", reason="a read key cannot write to a project")
        if project_id in fence:
            raise ValidationError(field="projects", reason=f"project {project_id} is listed twice")
        fence[project_id] = access
    rows = {str(r["id"]): r for r in await cache.get_project_rows_by_ids(list(fence))}
    for project_id in fence:
        row = rows.get(project_id)
        if row is None or row["archived"]:
            raise ValidationError(field="projects", reason=f"no active project {project_id}")
    return tuple(fence.items())


def _checked_actions(
    *, kind: str, scope: str, actions: Sequence[str] | None, known: frozenset[str] | None
) -> str | None:
    if actions is None:
        return None
    _limits_allowed(kind=kind, scope=scope, field="actions")
    names = sorted(set(actions))
    unknown = [n for n in names if known is not None and n not in known]
    if unknown:
        raise ValidationError(field="actions", reason=f"unknown action {unknown[0]!r}")
    return json.dumps(names)


async def has_any_active_key(cache: UnifiedCache) -> bool:
    """True if at least one non-revoked API key exists."""
    return await cache.has_active_api_key()


__all__ = [
    "APIKey",
    "MintedKey",
    "clear_verify_cache",
    "expand_fence",
    "has_any_active_key",
    "key_actor",
    "key_fence",
    "list_keys",
    "load_active",
    "mint",
    "parse_token",
    "revoke",
    "set_fence",
    "verify",
]
