from __future__ import annotations

import ipaddress
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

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
    # Managed agents can run commands here, so a keyless call from this computer is not the person.
    agents_present: bool = False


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


def origin_of(entry: str) -> str | None:
    """``entry`` as a browser sends it in ``Origin`` (``scheme://host[:port]``), or None."""
    parsed = urlsplit(entry)
    try:
        port = parsed.port
    except ValueError:
        return None
    plain = parsed.hostname and not (parsed.username or parsed.password or parsed.query)
    if parsed.scheme.lower() not in ("http", "https") or not plain or parsed.path not in ("", "/"):
        return None
    return f"{parsed.scheme.lower()}://{parsed.hostname}" + (f":{port}" if port else "")


def _read_origins(entries: list[str]) -> tuple[str, ...]:
    """Stored origins in the browser's form; one that is no website is kept, so it still blocks."""
    read: list[str] = []
    for entry in entries:
        origin = origin_of(entry)
        if origin is None:
            logger.warning("allowed origin %r is not a website address; it matches nothing", entry)
        read.append(origin or entry)
    return tuple(dict.fromkeys(read))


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
        # Only the access-control rows: the session epoch is not part of this form.
        await self._cache.replace_app_settings(
            {
                "allowed_origins": ",".join(s.allowed_origins),
                "allowed_ips": ",".join(s.allowed_ips),
                "require_master_key_for_dashboard": (
                    "1" if s.require_master_key_for_dashboard else "0"
                ),
                "trust_proxy_headers": "1" if s.trust_proxy_headers else "0",
            }
        )
        self._snapshot = None

    def forget_snapshot(self) -> None:
        """Re-read on the next request (after a change this store does not write itself)."""
        self._snapshot = None

    async def bump_session_epoch(self) -> int:
        """Revoke every session cookie issued so far; returns the new epoch."""
        epoch = await self._cache.update_app_counter(_EPOCH_KEY)
        self._snapshot = None
        return epoch

    async def sign_out_session(self, cookie: str) -> None:
        """Stop this one cookie (and any copy of it) from verifying, until it would have expired."""
        from notesmcp.security.session import digest, expires_at

        until = expires_at(cookie)
        if until is None:
            return
        async with self._cache.transaction():
            await self._cache.prune_app_settings_below(_SIGNED_OUT_PREFIX, int(time.time()))
            await self._cache.set_app_setting(_SIGNED_OUT_PREFIX + digest(cookie), str(until))
        self._snapshot = None

    async def password_hash(self) -> str | None:
        """The stored sign-in password hash, or None while the master key signs in."""
        return await self._cache.get_app_setting(_PASSWORD_KEY) or None

    async def set_password_hash(self, encoded: str | None) -> None:
        """Store (or, with None, clear) the sign-in password hash and sign every browser out."""
        if encoded is None:
            await self._cache.delete_app_setting(_PASSWORD_KEY)
        else:
            await self._cache.set_app_setting(_PASSWORD_KEY, encoded)
        await self.bump_session_epoch()

    async def instance_id(self) -> str:
        """This server's random id, made on first use and kept in the database for good."""
        if self._instance_id is None:
            # Read first: only the very first call needs the writer.
            stored = await self._cache.get_app_setting(_INSTANCE_KEY)
            self._instance_id = stored or await self._cache.ensure_app_setting(
                _INSTANCE_KEY, uuid.uuid4().hex
            )
        return self._instance_id

    async def _read(self) -> AppSettings:
        rows = await self._cache.list_app_settings()
        values: dict[str, tuple[str, str]] = {key: (value, at) for key, value, at in rows}
        updated_at = max(
            (ts for (key, (_v, ts)) in values.items() if key in _ACCESS_KEYS), default=None
        )
        allowed_ips = tuple(s for s in values.get("allowed_ips", ("", ""))[0].split(",") if s)
        _warn_invalid_ips(allowed_ips)
        return AppSettings(
            allowed_origins=_read_origins(
                [s for s in values.get("allowed_origins", ("", ""))[0].split(",") if s]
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
            agents_present=await self._cache.agents.has_managed_agents(),
        )


__all__ = ["AppSettings", "AppSettingsStore"]
