"""Settings operations shared by the Settings pages and the Settings JSON API."""

from __future__ import annotations

import hmac
import ipaddress
import logging
from collections.abc import Callable

from notesmcp.core.errors import ValidationError
from notesmcp.credentials.master_key import MasterKey, rotate_to
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.settings_store import AppSettings

logger = logging.getLogger(__name__)


class RotationRefused(Exception):
    """A master-key rotation request that must not proceed; ``kind`` says why."""

    def __init__(self, kind: str, field: str) -> None:
        super().__init__(kind)
        self.kind = kind  # current_mismatch | empty_or_unconfirmed | identical
        self.field = field


def check_rotation(existing: str | None, *, current: str, new_key: str, confirm: str) -> str:
    """Validate a rotation request and return the cleaned new key."""
    if not existing or not hmac.compare_digest(current.strip().encode(), existing.encode()):
        raise RotationRefused("current_mismatch", "current")
    new_key, confirm = new_key.strip(), confirm.strip()
    if not new_key or new_key != confirm:
        raise RotationRefused("empty_or_unconfirmed", "new_key")
    if new_key == existing:
        raise RotationRefused("identical", "new_key")
    return new_key


async def rotate_master_key(
    store: CredentialStore, *, existing: str | None, current: str, new_key: str, confirm: str
) -> tuple[MasterKey, int]:
    """Re-encrypt every credential under a new key, persist it, and return it with the count."""
    cleaned = check_rotation(existing, current=current, new_key=new_key, confirm=confirm)
    rotated = await store.rotate_master_key(new_key=cleaned)
    path = rotate_to(new_key=cleaned)
    logger.info(
        "master_key_rotated", extra={"path": str(path), "credentials_re_encrypted": rotated}
    )
    return MasterKey(value=cleaned, source="file", path=path), rotated


def build_security_settings(
    *,
    allowed_origins: list[str],
    allowed_ips: list[str],
    require_master_key_for_dashboard: bool,
    trust_proxy_headers: bool,
    client_ip: Callable[[bool], str | None],
    ip_allowed: Callable[[str, tuple[str, ...]], bool],
) -> AppSettings:
    """Validate the access-control form; refuse an IP list that would lock the caller out."""
    ips = tuple(i.strip() for i in allowed_ips if i.strip())
    for entry in ips:
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            raise ValidationError(
                field="allowed_ips", reason=f"not an IP or CIDR: {entry}"
            ) from exc
    me = client_ip(trust_proxy_headers)
    if ips and not ip_allowed(me or "", ips):
        raise ValidationError(
            field="allowed_ips", reason=f"this list would lock you out (you are {me or 'unknown'})"
        )
    return AppSettings(
        allowed_origins=tuple(o.strip() for o in allowed_origins if o.strip()),
        allowed_ips=ips,
        require_master_key_for_dashboard=require_master_key_for_dashboard,
        trust_proxy_headers=trust_proxy_headers,
    )
