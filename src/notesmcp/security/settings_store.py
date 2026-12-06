from __future__ import annotations

import ipaddress
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AppSettings:
    allowed_origins: tuple[str, ...] = field(default=())
    allowed_ips: tuple[str, ...] = field(default=())
    require_master_key_for_dashboard: bool = False
    trust_proxy_headers: bool = False
    updated_at: str | None = None
    # Bumped by sign-out; session cookies signed in an older epoch are refused.
    session_epoch: int = 0
    # Digests of cookies whose browser signed out, until those cookies would have expired anyway.
    signed_out_sessions: frozenset[str] = frozenset()


_ACCESS_KEYS = (
    "allowed_origins",
    "allowed_ips",
    "require_master_key_for_dashboard",
    "trust_proxy_headers",
)
_EPOCH_KEY = "session_epoch"
_SIGNED_OUT_PREFIX = "signed_out_session:"
_PASSWORD_KEY = "sign_in_password_hash"
# Names this server to clients (the phone keeps its outbox only for the same instance).
_INSTANCE_KEY = "instance_id"


def _warn_invalid_ips(entries: tuple[str, ...]) -> None:
    """Name each stored allowlist entry the gate will ignore (it matches no address)."""
    for entry in entries:
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError:
            logger.warning("allowlist entry %r is not an IP or CIDR; it is ignored", entry)


class AppSettingsStore:
    """Process-cached read-through store for app-level security settings."""

    def __init__(self, *, cache: UnifiedCache) -> None:
        self._cache = cache
        self._snapshot: AppSettings | None = None
        self._instance_id: str | None = None

    async def snapshot(self) -> AppSettings:
        if self._snapshot is None:
            self._snapshot = await self._read()
        return self._snapshot

    async def save(self, s: AppSettings) -> None:
        now = datetime.now(UTC).isoformat()
        # One transaction: a failed INSERT after the DELETE would leave no allowlist (allow all).
        async with self._cache.transaction() as conn:
            # Only the access-control rows: the session epoch is not part of this form.
            await conn.execute(
                f"DELETE FROM app_settings WHERE key IN ({','.join('?' * len(_ACCESS_KEYS))})",
                _ACCESS_KEYS,
            )
            await conn.executemany(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                [
                    ("allowed_origins", ",".join(s.allowed_origins), now),
                    ("allowed_ips", ",".join(s.allowed_ips), now),
                    (
                        "require_master_key_for_dashboard",
                        "1" if s.require_master_key_for_dashboard else "0",
                        now,
                    ),
                    (
                        "trust_proxy_headers",
                        "1" if s.trust_proxy_headers else "0",
                        now,
                    ),
                ],
            )
        self._snapshot = None

    async def bump_session_epoch(self) -> int:
        """Revoke every session cookie issued so far; returns the new epoch."""
        now = datetime.now(UTC).isoformat()
        async with self._cache.transaction() as conn:
            await conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, '1', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT), "
                "updated_at = excluded.updated_at",
                (_EPOCH_KEY, now),
            )
            async with conn.execute(
                "SELECT value FROM app_settings WHERE key = ?", (_EPOCH_KEY,)
            ) as cur:
                row = await cur.fetchone()
        self._snapshot = None
        return int(row[0]) if row else 0

    async def sign_out_session(self, cookie: str) -> None:
        """Stop this one cookie (and any copy of it) from verifying, until it would have expired."""
        from notesmcp.security.session import digest, expires_at

        until = expires_at(cookie)
        if until is None:
            return
        now = datetime.now(UTC).isoformat()
        async with self._cache.transaction() as conn:
            await conn.execute(
                "DELETE FROM app_settings WHERE key LIKE ? AND CAST(value AS INTEGER) < ?",
                (_SIGNED_OUT_PREFIX + "%", int(time.time())),
            )
            await conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (_SIGNED_OUT_PREFIX + digest(cookie), str(until), now),
            )
        self._snapshot = None

    async def password_hash(self) -> str | None:
        """The stored sign-in password hash, or None while the master key signs in."""
        async with (
            self._cache.connect() as conn,
            conn.execute("SELECT value FROM app_settings WHERE key = ?", (_PASSWORD_KEY,)) as cur,
        ):
            row = await cur.fetchone()
        return str(row[0]) if row and row[0] else None

    async def set_password_hash(self, encoded: str | None) -> None:
        """Store (or, with None, clear) the sign-in password hash and sign every browser out."""
        async with self._cache.transaction() as conn:
            if encoded is None:
                await conn.execute("DELETE FROM app_settings WHERE key = ?", (_PASSWORD_KEY,))
            else:
                await conn.execute(
                    "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                    "updated_at = excluded.updated_at",
                    (_PASSWORD_KEY, encoded, datetime.now(UTC).isoformat()),
                )
        await self.bump_session_epoch()

    async def instance_id(self) -> str:
        """This server's random id, made on first use and kept in the database for good."""
        if self._instance_id is None:
            async with self._cache.transaction() as conn:
                await conn.execute(
                    "INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (_INSTANCE_KEY, uuid.uuid4().hex, datetime.now(UTC).isoformat()),
                )
                async with conn.execute(
                    "SELECT value FROM app_settings WHERE key = ?", (_INSTANCE_KEY,)
                ) as cur:
                    row = await cur.fetchone()
            if row is None:
                raise RuntimeError("instance_id was not stored")
            self._instance_id = str(row[0])
        return self._instance_id

    async def _read(self) -> AppSettings:
        async with (
            self._cache.connect() as conn,
            conn.execute("SELECT key, value, updated_at FROM app_settings") as cur,
        ):
            rows = await cur.fetchall()
        values: dict[str, tuple[str, str]] = {row[0]: (row[1], row[2]) for row in rows}
        updated_at = max(
            (ts for (key, (_v, ts)) in values.items() if key in _ACCESS_KEYS), default=None
        )
        allowed_ips = tuple(s for s in values.get("allowed_ips", ("", ""))[0].split(",") if s)
        _warn_invalid_ips(allowed_ips)
        return AppSettings(
            allowed_origins=tuple(
                s for s in values.get("allowed_origins", ("", ""))[0].split(",") if s
            ),
            allowed_ips=allowed_ips,
            require_master_key_for_dashboard=values.get(
                "require_master_key_for_dashboard", ("0", "")
            )[0]
            == "1",
            trust_proxy_headers=values.get("trust_proxy_headers", ("0", ""))[0] == "1",
            updated_at=updated_at,
            session_epoch=int(values.get(_EPOCH_KEY, ("0", ""))[0] or 0),
            signed_out_sessions=frozenset(
                key.removeprefix(_SIGNED_OUT_PREFIX)
                for key, (until, _ts) in values.items()
                if key.startswith(_SIGNED_OUT_PREFIX) and int(until or 0) >= time.time()
            ),
        )


__all__ = ["AppSettings", "AppSettingsStore"]
