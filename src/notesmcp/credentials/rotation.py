"""Settle a master-key rotation that stopped between staging the new key and the final swap.

The pair ``master.key`` / ``master.key.new`` plus the stored ciphertexts decide what happened:
whichever key reads a stored credential is the one the database was committed under.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal

from notesmcp.core.errors import ConfigError, CredentialsUnreadableError
from notesmcp.credentials.crypto import decrypt
from notesmcp.credentials.master_key import _read_file, _staged_path
from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)

RotationState = Literal["normal", "not_committed", "promoted", "empty_discarded", "empty_promoted"]


async def _stored_ciphertexts(store: CredentialStore) -> list[bytes]:
    async with (
        store._cache.connect() as conn,
        conn.execute("SELECT value_encrypted FROM credentials ORDER BY source, key") as cur,
    ):
        return [bytes(row[0]) for row in await cur.fetchall()]


def _reads_any(ciphertexts: list[bytes], key: str | None) -> bool:
    if not key:
        return False
    for ciphertext in ciphertexts:
        try:
            decrypt(ciphertext, master_key=key)
        except (CredentialsUnreadableError, ValueError):
            continue
        return True
    return False


async def reconcile_staged_rotation(
    store: CredentialStore,
    config_dir: Path | None = None,
    *,
    promote_when_empty: bool = False,
) -> RotationState:
    """Promote or drop ``master.key.new`` to match the database; never deletes an undecidable key.

    ``promote_when_empty`` is for a rotation request whose store has already taken the new key.
    Raises ``ConfigError`` naming both files when neither key reads a stored credential.
    """
    staged_path = _staged_path(config_dir)
    live_path = staged_path.with_name("master.key")
    state: RotationState
    if not staged_path.exists():
        state = "normal"
    else:
        ciphertexts = await _stored_ciphertexts(store)
        if not ciphertexts:
            state = "empty_promoted" if promote_when_empty else "empty_discarded"
        elif _reads_any(ciphertexts, _read_file(live_path)):
            state = "not_committed"
        elif _reads_any(ciphertexts, _read_file(staged_path)):
            state = "promoted"
        else:
            logger.error(
                "master_key_rotation_unresolved",
                extra={"path": str(live_path), "staged_path": str(staged_path)},
            )
            raise ConfigError(
                f"Neither {live_path} nor {staged_path} decrypts the stored credentials. Both "
                "files are kept: restore the key the credentials were saved under as "
                f"{live_path}, then delete {staged_path}."
            )
        if state in {"promoted", "empty_promoted"}:
            os.replace(staged_path, live_path)
        else:
            staged_path.unlink()
    logger.info("master_key_rotation_reconciled", extra={"state": state, "path": str(live_path)})
    return state


__all__ = ["RotationState", "reconcile_staged_rotation"]
