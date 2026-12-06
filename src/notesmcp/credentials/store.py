from __future__ import annotations

import asyncio
import base64
import logging
from datetime import UTC, datetime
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
            now = datetime.now(UTC).isoformat()
            async with self._cache.transaction() as conn:
                await conn.execute(
                    "INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (_SALT_KEY, base64.b64encode(new_salt()).decode("ascii"), now),
                )
                async with conn.execute(
                    "SELECT value FROM app_settings WHERE key = ?", (_SALT_KEY,)
                ) as cur:
                    row = await cur.fetchone()
            if row is None:
                raise CredentialsUnreadableError("the credential salt could not be stored")
            self._salt = base64.b64decode(row[0])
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
            async with (
                self._cache.connect() as conn,
                conn.execute(
                    "SELECT value_encrypted FROM credentials "
                    "WHERE substr(value_encrypted, 1, 1) != ?",
                    (_V2_PREFIX,),
                ) as cur,
            ):
                legacy = [bytes(r[0]) for r in await cur.fetchall()]
            await self._derive_for_rows(mk, legacy)
            self._derived_for = mk
        return mk

    async def set(self, source: str, key: str, value: str) -> None:
        mk = await self._ready_key()
        ct = encrypt(value, master_key=mk, salt=await self._install_salt())
        now = datetime.now(UTC).isoformat()
        async with self._cache.transaction() as conn:
            await conn.execute(
                "INSERT INTO credentials (source, key, value_encrypted, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(source, key) DO UPDATE SET "
                "value_encrypted=excluded.value_encrypted, "
                "updated_at=excluded.updated_at",
                (source, key, ct, now),
            )

    async def get(self, source: str, key: str) -> str | None:
        mk = await self._ready_key()
        async with (
            self._cache.connect() as conn,
            conn.execute(
                "SELECT value_encrypted FROM credentials WHERE source=? AND key=?",
                (source, key),
            ) as cur,
        ):
            row = await cur.fetchone()
        if row is None:
            return None
        return decrypt(row[0], master_key=mk)

    async def delete(self, source: str, key: str) -> None:
        self._require_key()
        async with self._cache.transaction() as conn:
            await conn.execute("DELETE FROM credentials WHERE source=? AND key=?", (source, key))

    async def delete_all(self, source: str) -> list[str]:
        """Remove every stored field of ``source``; returns the keys that were stored."""
        self._require_key()
        async with self._cache.transaction() as conn:
            async with conn.execute(
                "SELECT key FROM credentials WHERE source=? ORDER BY key", (source,)
            ) as cur:
                keys = [str(r[0]) for r in await cur.fetchall()]
            await conn.execute("DELETE FROM credentials WHERE source=?", (source,))
        return keys

    async def readable_for(self, source: str) -> dict[str, str]:
        """The saved fields of ``source`` that the current key can decrypt.

        A field saved under another master key reads as not saved (and is logged by name, never by
        value), so a Settings page can still show the source and let it be entered again.
        """
        mk = await self._ready_key()
        async with (
            self._cache.connect() as conn,
            conn.execute(
                "SELECT key, value_encrypted FROM credentials WHERE source=?",
                (source,),
            ) as cur,
        ):
            rows = await cur.fetchall()
        readable: dict[str, str] = {}
        for key, ciphertext in rows:
            try:
                readable[key] = decrypt(ciphertext, master_key=mk)
            except CredentialsUnreadableError:
                logger.warning(
                    "saved_credential_unreadable", extra={"source": source, "field": key}
                )
        return readable

    async def list_for(self, source: str) -> dict[str, str]:
        mk = await self._ready_key()
        async with (
            self._cache.connect() as conn,
            conn.execute(
                "SELECT key, value_encrypted FROM credentials WHERE source=?",
                (source,),
            ) as cur,
        ):
            rows = await cur.fetchall()
        return {k: decrypt(ct, master_key=mk) for (k, ct) in rows}

    async def has_credentials(self) -> bool:
        """Whether any credential is stored; works on a locked store."""
        async with (
            self._cache.connect() as conn,
            conn.execute("SELECT 1 FROM credentials LIMIT 1") as cur,
        ):
            return await cur.fetchone() is not None

    async def any_readable_with(self, master_key: str) -> bool:
        """Whether ``master_key`` decrypts any stored credential; works on a locked store."""
        async with (
            self._cache.connect() as conn,
            conn.execute("SELECT value_encrypted FROM credentials ORDER BY source, key") as cur,
        ):
            ciphertexts = [bytes(row[0]) for row in await cur.fetchall()]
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
            async with self._cache.transaction() as conn:
                # ORDER BY pins the per-row update sequence so the rollback
                # behaviour stays deterministic across SQLite versions and
                # makes the corresponding rollback test reproducible.
                async with conn.execute(
                    "SELECT source, key, value_encrypted FROM credentials ORDER BY source, key"
                ) as cur:
                    rows = list(await cur.fetchall())
                for source, key, ct in rows:
                    plaintext = decrypt(ct, master_key=old)
                    new_ct = encrypt(plaintext, master_key=new_key, salt=salt)
                    await conn.execute(
                        "UPDATE credentials SET value_encrypted=? WHERE source=? AND key=?",
                        (new_ct, source, key),
                    )
                await conn.execute(
                    "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                    "updated_at=excluded.updated_at",
                    (
                        _SALT_KEY,
                        base64.b64encode(salt).decode("ascii"),
                        datetime.now(UTC).isoformat(),
                    ),
                )
            self._master_key = new_key
            self._salt = salt
            self._derived_for = new_key
            return len(rows)


__all__ = ["CredentialStore"]
