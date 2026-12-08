"""Settings operations shared by the Settings pages and the Settings JSON API."""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import logging
import weakref
from urllib.parse import urlsplit

from notesmcp.core.errors import ValidationError
from notesmcp.credentials.master_key import MasterKey, commit_rotation, stage_rotation
from notesmcp.credentials.rotation import reconcile_staged_rotation
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.middleware import ip_allowed
from notesmcp.security.settings_store import AppSettings

logger = logging.getLogger(__name__)

_rotation_locks: weakref.WeakKeyDictionary[CredentialStore, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


# Shown when a rotation is refused because the environment supplies the key.
ENV_ROTATION_MESSAGE = (
    "The master key is set by the NOTESMCP_MASTER_KEY environment variable, so it cannot be "
    "changed here. Change the variable, restart, and enter your source credentials again."
)


class PasswordRefused(ValidationError):
    """A sign-in password change that must not proceed; ``field`` names the form field."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(field=field, reason=reason)


def check_new_password(
    *,
    existing_hash: str | None,
    current: str,
    new_password: str,
    confirm: str,
    master_key: str | None,
) -> str:
    """Validate a set/change request and return the hash to store."""
    from notesmcp.security.password import MIN_LENGTH, hash_password, verify_password

    if existing_hash is not None and not verify_password(current, existing_hash):
        raise PasswordRefused("current", "the current password did not match")
    if len(new_password) < MIN_LENGTH:
        raise PasswordRefused("new_password", f"use at least {MIN_LENGTH} characters")
    if master_key and hmac.compare_digest(new_password.encode(), master_key.encode()):
        raise PasswordRefused("new_password", "must differ from the master key")
    if new_password != confirm:
        raise PasswordRefused("confirm", "does not match the new password")
    return hash_password(new_password)


_ROTATION_REASONS = {
    "current_mismatch": "current master key did not match",
    "empty_or_unconfirmed": "empty or does not match the confirmation",
    "identical": "identical to the current key",
    "from_environment": ENV_ROTATION_MESSAGE,
}


class RotationRefused(ValidationError):
    """A master-key rotation request that must not proceed; ``kind`` says why."""

    def __init__(self, kind: str) -> None:
        self.kind = kind  # current_mismatch | empty_or_unconfirmed | identical | from_environment
        field = "current" if kind in {"current_mismatch", "from_environment"} else "new_key"
        super().__init__(field=field, reason=_ROTATION_REASONS[kind])


def check_rotation(
    existing: str | None, *, current: str, new_key: str, confirm: str, source: str = "file"
) -> str:
    """Validate a rotation request and return the cleaned new key."""
    if source == "env":
        # The variable wins at every start, so a rotated key would be ignored and the stored
        # credentials could no longer be read.
        raise RotationRefused("from_environment")
    if not existing or not hmac.compare_digest(current.strip().encode(), existing.encode()):
        raise RotationRefused("current_mismatch")
    new_key, confirm = new_key.strip(), confirm.strip()
    if not new_key or new_key != confirm:
        raise RotationRefused("empty_or_unconfirmed")
    if new_key == existing:
        raise RotationRefused("identical")
    return new_key


async def rotate_master_key(
    store: CredentialStore,
    *,
    existing: str | None,
    current: str,
    new_key: str,
    confirm: str,
    source: str = "file",
) -> MasterKey:
    """Re-encrypt every credential under a new key, persist it, and return the new key.

    The new key is staged, the database committed, then the key file swapped. A failure or
    cancellation in between is reconciled from what is on disk, so it is recoverable at the
    latest at the next start.
    """
    cleaned = check_rotation(
        existing, current=current, new_key=new_key, confirm=confirm, source=source
    )
    store_rotated = False
    # Rotations share master.key.new, so stage, re-encrypt and swap run one rotation at a time.
    async with _rotation_locks.setdefault(store, asyncio.Lock()):
        try:
            stage_rotation(new_key=cleaned)
            rotated = await store.rotate_master_key(new_key=cleaned)
            store_rotated = True
            path = commit_rotation()
        except BaseException:
            try:
                await asyncio.shield(
                    reconcile_staged_rotation(store, promote_when_empty=store_rotated)
                )
            except Exception:
                logger.exception("master_key_rotation_reconcile_failed")
            raise
    logger.info(
        "master_key_rotated", extra={"path": str(path), "credentials_re_encrypted": rotated}
    )
    return MasterKey(value=cleaned, source="file", path=path)


def _origin(entry: str) -> str:
    """``entry`` as a browser sends it in ``Origin`` (``scheme://host[:port]``), or refused."""
    parsed = urlsplit(entry)
    try:
        port = parsed.port
    except ValueError:
        port = None
    plain = parsed.hostname and not (parsed.username or parsed.password or parsed.query)
    if parsed.scheme.lower() not in ("http", "https") or not plain or parsed.path not in ("", "/"):
        raise ValidationError(
            field="allowed_origins",
            reason=f"not a website address like https://example.com: {entry}",
        )
    return f"{parsed.scheme.lower()}://{parsed.hostname}" + (f":{port}" if port else "")


def build_security_settings(
    *,
    allowed_origins: list[str],
    allowed_ips: list[str],
    require_master_key_for_dashboard: bool,
    trust_proxy_headers: bool,
    client_ip: str,
    client_origin: str | None,
) -> AppSettings:
    """Validate the access-control form; refuse a list that would lock the caller out."""
    ips = tuple(i.strip() for i in allowed_ips if i.strip())
    for entry in ips:
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            raise ValidationError(
                field="allowed_ips", reason=f"not an IP or CIDR: {entry}"
            ) from exc
    if ips and not ip_allowed(client_ip, ips):
        raise ValidationError(
            field="allowed_ips",
            reason=(
                "This list would lock you out: your own address "
                f"({client_ip or 'unknown'}) is not in it. Add it first."
            ),
        )
    origins = tuple(dict.fromkeys(_origin(o.strip()) for o in allowed_origins if o.strip()))
    if origins and client_origin is not None and client_origin not in origins:
        raise ValidationError(
            field="allowed_origins",
            reason=(
                f"This list would lock you out: this page's address ({client_origin}) "
                "is not in it. Add it first."
            ),
        )
    return AppSettings(
        allowed_origins=origins,
        allowed_ips=ips,
        require_master_key_for_dashboard=require_master_key_for_dashboard,
        trust_proxy_headers=trust_proxy_headers,
    )
