from __future__ import annotations

import asyncio
import base64
import logging
from typing import TYPE_CHECKING

from notesmcp.core.errors import (
    CredentialsLockedError,
    CredentialsUnreadableError,
    ValidationError,
)
from notesmcp.credentials.crypto import (
    SALT_BYTES,
    decrypt,
    derive_key_off_loop,
    encrypt,
    new_salt,
)

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

# One random PBKDF2 salt per install: every row is written with it, so the key is derived once.
_SALT_KEY = "credential_kdf_salt"
_V2_PREFIX = b"\x02"
# Earlier keys kept for reads that began before a rotation committed.
_EARLIER_KEYS_KEPT = 4


def _salt_of(ciphertext: bytes) -> bytes | None:
    """The salt a v2 ciphertext carries, or None for the legacy formats."""
    if ciphertext[:1] == _V2_PREFIX and len(ciphertext) > 1 + SALT_BYTES:
        return bytes(ciphertext[1 : 1 + SALT_BYTES])
    return None


class CredentialStore:
    """Encrypted per-source per-field credential storage.

    Locked when master_key is None: every read and write raises
    CredentialsLockedError so callers cannot silently mis-use a locked store.
    """

    def __init__(self, *, cache: UnifiedCache, master_key: str | None) -> None:
        self._cache = cache
        self._master_key = master_key
        # Serialise rotations so two concurrent /settings/security/master-key
        # POSTs cannot interleave their decrypt-encrypt-update loops. Without
        # this, caller B could read the row set after caller A's COMMIT and
        # then attempt to decrypt rows that are already encrypted under
        # caller A's new key.
        self._rotation_lock = asyncio.Lock()
        self._derived_for: str | None = None
        self._salt: bytes | None = None
        # Keys before the last few rotations, newest first, in memory only: a new key is in use
        # before its rotation commits, so a slow reader on another connection may still see rows
        # under an earlier one, across more than one rotation.
        self._earlier_keys: list[str] = []

    @property
    def is_locked(self) -> bool:
        return not self._master_key

    def _require_key(self) -> str:
        if not self._master_key:
            raise CredentialsLockedError("master key not configured")
        return self._master_key

    async def _install_salt(self) -> bytes:
        """This install's salt, created on first use and kept in ``app_settings``."""
        if self._salt is None:
            stored = await self._cache.ensure_app_setting(
                _SALT_KEY, base64.b64encode(new_salt()).decode("ascii")
            )
            self._salt = base64.b64decode(stored)
        return self._salt

    async def _derive_for_rows(self, master_key: str, ciphertexts: list[bytes]) -> None:
        """Derive, off the event loop, every key these rows need (legacy rows: the v1 key)."""
        for salt in {_salt_of(ct) for ct in ciphertexts}:
            await derive_key_off_loop(master_key, salt)

    async def _ready_key(self) -> str:
        """The current key, its PBKDF2 derivations done off the event loop on first use."""
        mk = self._require_key()
        if mk != self._derived_for:
            await derive_key_off_loop(mk, await self._install_salt())
            legacy = await self._cache.list_credential_ciphertexts_not_starting(_V2_PREFIX)
            await self._derive_for_rows(mk, legacy)
            self._derived_for = mk
        return mk

    async def set(self, source: str, key: str, value: str) -> None:
        await self._ready_key()  # the slow derivations, before taking the writer
        # Encrypted and written in one transaction, which a rotation's cannot interleave with:
        # a value encrypted under the old key never lands after a rotation commits.
        async with self._cache.transaction():
            mk = await self._ready_key()
            ct = encrypt(value, master_key=mk, salt=await self._install_salt())
            await self._cache.set_credential(source, key, ct)

    async def get(self, source: str, key: str) -> str | None:
        mk = await self._ready_key()
        ciphertext = await self._cache.get_credential(source, key)
        return None if ciphertext is None else await self._decrypt(ciphertext, mk)

    async def delete(self, source: str, key: str) -> None:
        self._require_key()
        await self._cache.delete_credential(source, key)

    async def delete_all(self, source: str) -> list[str]:
        """Remove every stored field of ``source``; returns the keys that were stored."""
        self._require_key()
        return await self._cache.delete_credentials(source)

    async def readable_for(self, source: str) -> dict[str, str]:
        """The saved fields of ``source`` that the current key can decrypt.

        A field saved under another master key reads as not saved (and is logged by name, never by
        value), so a Settings page can still show the source and let it be entered again.
        """
        mk = await self._ready_key()
        readable: dict[str, str] = {}
        for _, key, ciphertext in await self._cache.list_credential_rows(source):
            try:
                readable[key] = await self._decrypt(ciphertext, mk)
            except CredentialsUnreadableError:
                logger.warning(
                    "saved_credential_unreadable", extra={"source": source, "field": key}
                )
        return readable

    async def list_for(self, source: str) -> dict[str, str]:
        mk = await self._ready_key()
        rows = await self._cache.list_credential_rows(source)
        return {k: await self._decrypt(ct, mk) for (_, k, ct) in rows}

    async def _decrypt(self, ciphertext: bytes, captured: str) -> str:
        """A row under one of the keys this store holds: the one the read started with, the one
        current now (a rotation that failed at commit put the old one back meanwhile), or one
        before the last rotations (a row read before they committed). Each key is derived off
        the event loop first, so a key not derived yet never stalls it."""
        candidates = (captured, self._master_key, *self._earlier_keys)
        keys = dict.fromkeys(k for k in candidates if k)
        unreadable: CredentialsUnreadableError | None = None
        for key in keys:
            if key != captured:  # the read's own key was derived by _ready_key already
                await derive_key_off_loop(key, _salt_of(ciphertext))
            try:
                return decrypt(ciphertext, master_key=key)
            except CredentialsUnreadableError as e:
                unreadable = unreadable or e
        assert unreadable is not None  # captured is a key, so one was tried
        raise unreadable

    async def has_credentials(self) -> bool:
        """Whether any credential is stored; works on a locked store."""
        return await self._cache.has_credentials()

    async def any_readable_with(self, master_key: str) -> bool:
        """Whether ``master_key`` decrypts any stored credential; works on a locked store."""
        ciphertexts = [ct for _, _, ct in await self._cache.list_credential_rows()]
        await self._derive_for_rows(master_key, ciphertexts)
        for ciphertext in ciphertexts:
            try:
                decrypt(ciphertext, master_key=master_key)
            except (CredentialsUnreadableError, ValueError):
                continue
            return True
        return False

    async def rotate_master_key(self, *, new_key: str) -> int:
        """Re-encrypt every stored credential under ``new_key`` and swap.

        Decrypts each row with the current key, re-encrypts with ``new_key``,
        and updates the row in a single transaction. On any failure the
        transaction rolls back and the in-memory key stays unchanged so a
        wrong-key submission can't half-rotate the store. Returns the number
        of credential rows re-encrypted.

        Raises ``CredentialsLockedError`` if the store is currently locked
        (no current key to decrypt with) or ``ValidationError`` if ``new_key`` is
        empty.
        """
        if not new_key:
            raise ValidationError(field="new_key", reason="must be non-empty")
        async with self._rotation_lock:
            old = await self._ready_key()
            # Rotation also draws a fresh salt, and rewrites legacy rows in the current format.
            salt = new_salt()
            await derive_key_off_loop(new_key, salt)
            previous = (self._master_key, self._salt, self._derived_for, list(self._earlier_keys))
            try:
                async with self._cache.transaction():
                    rows = await self._cache.list_credential_rows()
                    # Every row decrypts before anything is written: one bad row rotates nothing.
                    rewritten = [
                        (
                            source,
                            key,
                            encrypt(decrypt(ct, master_key=old), master_key=new_key, salt=salt),
                        )
                        for source, key, ct in rows
                    ]
                    await self._cache.replace_credential_ciphertexts(rewritten)
                    await self._cache.set_app_setting(
                        _SALT_KEY, base64.b64encode(salt).decode("ascii")
                    )
                    # Swapped before the commit, so a save waiting for the writer encrypts with
                    # the new key; put back if the commit fails.
                    self._earlier_keys = [old, *self._earlier_keys][:_EARLIER_KEYS_KEPT]
                    self._master_key, self._salt, self._derived_for = new_key, salt, new_key
            except BaseException:
                (self._master_key, self._salt, self._derived_for, self._earlier_keys) = previous
                raise
            return len(rows)


__all__ = ["CredentialStore"]
