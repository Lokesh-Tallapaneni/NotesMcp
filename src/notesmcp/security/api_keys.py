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
import logging
import secrets
import time
import weakref
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from notesmcp.core.errors import ValidationError
from notesmcp.security.scope import KINDS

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

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= _now_iso()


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
# verify() that read the row before the revoke cannot put it back afterwards.
_VERIFY_TTL_SECS: Final[float] = 60.0
_VERIFY_CACHE_MAX: Final[int] = 4096


@dataclass(slots=True)
class _VerifyCache:
    entries: dict[bytes, tuple[APIKey, float]] = field(default_factory=dict)
    generation: int = 0

    def store(self, secret_hash: bytes, key: APIKey, until: float, *, generation: int) -> None:
        if generation != self.generation:
            return
        if len(self.entries) >= _VERIFY_CACHE_MAX:
            # Approximate LRU: dicts keep insertion order, so drop the oldest half.
            for old_key in list(self.entries)[: len(self.entries) - _VERIFY_CACHE_MAX // 2]:
                self.entries.pop(old_key, None)
        self.entries[secret_hash] = (key, until)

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
) -> MintedKey:
    """Generate and persist a new key. Returns the secret exactly once.

    ``scope`` is ``read`` (queries only), ``write`` (also create/edit/message) or ``admin``
    (also sync and source management). ``expires_at`` makes the key stop working at that time.
    ``kind`` is ``agent`` (an AI tool; its changes wait for review) or ``person`` (an app the
    owner uses, treated like the dashboard).
    """
    if not label or not label.strip():
        raise ValidationError(field="label", reason="must be non-empty")
    if scope not in {"read", "write", "admin"}:
        raise ValidationError(field="scope", reason=f"must be read, write or admin (got {scope!r})")
    if kind not in KINDS:
        raise ValidationError(field="kind", reason=f"must be agent or person (got {kind!r})")
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise ValidationError(field="expires_at", reason="must be in the future")
    label = label.strip()
    # Prefix has its own 48-bit entropy so collisions are negligible; retry
    # at the SQL layer if one ever fires.
    prefix = secrets.token_urlsafe(_PREFIX_LEN)[:_PREFIX_LEN]
    secret = secrets.token_urlsafe(_SECRET_BYTES)
    secret_hash = _hash_secret(secret)
    async with cache.transaction() as conn:
        await conn.execute(
            "INSERT INTO api_keys "
            "(prefix, secret_sha256, label, created_at, scope, expires_at, kind) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                prefix,
                secret_hash,
                label,
                _now_iso(),
                scope,
                expires_at.astimezone(UTC).isoformat() if expires_at else None,
                kind,
            ),
        )
    token = f"{_TOKEN_PREFIX}{prefix}{_SEP}{secret}"
    logger.info(
        "api_key_minted", extra={"prefix": prefix, "label": label, "scope": scope, "kind": kind}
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
    cached = verify_cache.entries.get(secret_hash)
    if cached is not None and cached[1] > now_mono:
        return None if cached[0].is_expired else cached[0]

    async with cache.transaction() as conn:
        async with conn.execute(
            "SELECT secret_sha256, label, created_at, last_used_at, revoked_at, scope, "
            "expires_at, kind FROM api_keys WHERE prefix=? AND revoked_at IS NULL",
            (prefix,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        stored_hash, label, created_at, _last_used_at, revoked_at, scope, expires_at, kind = row
        if not hmac.compare_digest(bytes(stored_hash), secret_hash):
            return None
        if expires_at is not None and str(expires_at) <= _now_iso():
            return None
        # Stamp last_used_at. Best-effort; a failure here shouldn't deny access.
        now = _now_iso()
        try:
            await conn.execute("UPDATE api_keys SET last_used_at=? WHERE prefix=?", (now, prefix))
        except Exception:
            # exc_info=True so the root cause survives the best-effort swallow.
            logger.warning(
                "api_key_last_used_update_failed",
                extra={"prefix": prefix},
                exc_info=True,
            )
        key = APIKey(
            prefix=prefix,
            label=label,
            created_at=created_at,
            last_used_at=now,
            revoked_at=revoked_at,
            scope=str(scope),
            expires_at=str(expires_at) if expires_at else None,
            kind=str(kind),
        )
        verify_cache.store(secret_hash, key, now_mono + _VERIFY_TTL_SECS, generation=generation)
        return key


async def list_keys(cache: UnifiedCache) -> list[APIKey]:
    """Return every minted key (active + revoked) for the UI list view."""
    async with (
        cache.connect() as conn,
        conn.execute(
            "SELECT prefix, label, created_at, last_used_at, revoked_at, scope, expires_at, kind "
            "FROM api_keys ORDER BY revoked_at IS NULL DESC, created_at DESC"
        ) as cur,
    ):
        rows = list(await cur.fetchall())
    return [
        APIKey(
            prefix=str(prefix),
            label=str(label),
            created_at=str(created_at),
            last_used_at=str(last_used_at) if last_used_at else None,
            revoked_at=str(revoked_at) if revoked_at else None,
            scope=str(scope),
            expires_at=str(expires_at) if expires_at else None,
            kind=str(kind),
        )
        for (prefix, label, created_at, last_used_at, revoked_at, scope, expires_at, kind) in rows
    ]


async def revoke(cache: UnifiedCache, *, prefix: str) -> bool:
    """Mark a key as revoked so it stops authenticating. Returns False on miss."""
    if not prefix:
        return False
    async with cache.transaction() as conn:
        cur = await conn.execute(
            "UPDATE api_keys SET revoked_at=? WHERE prefix=? AND revoked_at IS NULL",
            (_now_iso(), prefix),
        )
        affected = cur.rowcount
    if affected:
        # Whole-cache clear: entries are keyed on secret_hash and only the prefix is known here.
        clear_verify_cache(cache)
        logger.info("api_key_revoked", extra={"prefix": prefix})
    return bool(affected)


async def has_any_active_key(cache: UnifiedCache) -> bool:
    """True if at least one non-revoked API key exists."""
    async with (
        cache.connect() as conn,
        conn.execute("SELECT 1 FROM api_keys WHERE revoked_at IS NULL LIMIT 1") as cur,
    ):
        row = await cur.fetchone()
    return row is not None


__all__ = [
    "APIKey",
    "MintedKey",
    "clear_verify_cache",
    "has_any_active_key",
    "list_keys",
    "mint",
    "parse_token",
    "revoke",
    "verify",
]
