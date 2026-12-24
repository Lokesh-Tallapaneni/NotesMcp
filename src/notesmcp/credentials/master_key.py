"""Bootstrap and rotate the master key that encrypts the credential store.

The master key is resolved on startup in this order:

1. ``NOTESMCP_MASTER_KEY`` environment variable (highest precedence).
2. ``<config_dir>/master.key`` file (mode ``0o600``) if it exists.
3. Auto-generate a 32-byte cryptographic random key and write it to
   ``<config_dir>/master.key``. The first start of a fresh deploy hits this
   path and the dashboard shows a one-time banner reminding the operator to
   either set ``NOTESMCP_MASTER_KEY`` or rotate the key from the UI.

A rotation writes the new key to ``master.key.new`` (``stage_rotation``), re-encrypts the
store, then replaces ``master.key`` with it (``commit_rotation``). A rotation interrupted in
between is settled by ``notesmcp.credentials.rotation``, at the latest at the next start.

There is no global default password. Shipping the same hard-coded key in
every install would make every deploy trivially decryptable — instead each
deploy gets its own randomly generated key the first time it boots.
"""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

import platformdirs

from notesmcp.core.errors import ValidationError
from notesmcp.core.secure_file import write_private

logger = logging.getLogger(__name__)

_KEY_BYTES = 32


@dataclass(frozen=True, slots=True)
class MasterKey:
    """Resolved master key plus where it came from."""

    value: str = field(repr=False)  # never in a repr, a log line or a traceback
    source: str  # "env" | "file" | "auto"
    path: Path | None  # None when source is "env"


def default_config_dir() -> Path:
    """Cross-platform user config dir. Honors ``NOTESMCP_CONFIG_DIR`` for tests."""
    override = os.environ.get("NOTESMCP_CONFIG_DIR")
    if override:
        return Path(override)
    return Path(platformdirs.user_config_dir(appname="notesmcp", appauthor=False))


def _read_file(path: Path) -> str | None:
    """Return the key stored in ``path`` or ``None`` if absent/empty."""
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8").strip()
    return text or None


def _write_file(path: Path, key: str) -> None:
    """Write ``key`` to ``path``, its owner's alone, creating parents."""
    write_private(path, key + "\n")


def generate() -> str:
    """Return a fresh urlsafe-b64-encoded 32-byte secret."""
    return secrets.token_urlsafe(_KEY_BYTES)


def describe_existing(*, config_dir: Path | None = None) -> MasterKey | None:
    """The key a running server would use (env, then ``master.key``), without generating one."""
    env_value = os.environ.get("NOTESMCP_MASTER_KEY")
    if env_value:
        return MasterKey(value=env_value, source="env", path=None)
    key_path = (config_dir or default_config_dir()) / "master.key"
    on_disk = _read_file(key_path)
    return MasterKey(value=on_disk, source="file", path=key_path) if on_disk else None


def read_existing(*, config_dir: Path | None = None) -> str | None:
    """The key value a running server would use, without generating one."""
    found = describe_existing(config_dir=config_dir)
    return found.value if found else None


def load_or_generate(*, config_dir: Path | None = None) -> MasterKey:
    """Resolve a master key from env / file / fresh generation.

    Side-effects: writes a freshly generated key to ``<config_dir>/master.key``
    so subsequent restarts pick it up via the file path. Logs ``master_key_*``
    at INFO so operators see which source won.
    """
    env_value = os.environ.get("NOTESMCP_MASTER_KEY")
    if env_value:
        logger.info("master_key_loaded", extra={"source": "env"})
        return MasterKey(value=env_value, source="env", path=None)

    cfg = config_dir or default_config_dir()
    key_path = cfg / "master.key"

    on_disk = _read_file(key_path)
    if on_disk:
        logger.info("master_key_loaded", extra={"source": "file", "path": str(key_path)})
        return MasterKey(value=on_disk, source="file", path=key_path)

    generated = generate()
    _write_file(key_path, generated)
    logger.warning(
        "master_key_generated",
        extra={
            "path": str(key_path),
            "hint": "rotate via /settings/security/master-key or set NOTESMCP_MASTER_KEY",
        },
    )
    return MasterKey(value=generated, source="auto", path=key_path)


def _staged_path(config_dir: Path | None) -> Path:
    return (config_dir or default_config_dir()) / "master.key.new"


def stage_rotation(*, new_key: str, config_dir: Path | None = None) -> Path:
    """Write ``new_key`` beside the live key file without touching it; returns the staged path."""
    if not new_key:
        raise ValidationError(field="new_key", reason="must be non-empty")
    staged = _staged_path(config_dir)
    _write_file(staged, new_key)
    return staged


def commit_rotation(*, config_dir: Path | None = None) -> Path:
    """Atomically make the staged key the live ``master.key``; returns the live path."""
    staged = _staged_path(config_dir)
    path = staged.with_name("master.key")
    os.replace(staged, path)
    logger.info("master_key_rotated", extra={"path": str(path)})
    return path


__all__ = [
    "MasterKey",
    "commit_rotation",
    "default_config_dir",
    "generate",
    "load_or_generate",
    "stage_rotation",
]
