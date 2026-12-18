"""Writing ``config.toml``: the Setup screen and the desktop app change single settings in it.

Comments, other keys and tables stay as the user wrote them (tomlkit keeps the layout).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError

from notesmcp.config import config_toml_path
from notesmcp.core.errors import ConfigError

# The file may hold a provider's token, so only its owner reads it (as master.key).
_PRIVATE = 0o600


def update_config_toml(changes: Mapping[str, object | None], *, path: Path | None = None) -> Path:
    """Set top-level keys (``None`` removes one) and write the file atomically; returns its path.

    The new file is the owner's alone (0600), whatever mode the old one had.
    """
    target = path or config_toml_path()
    try:
        doc = (
            tomlkit.parse(target.read_text(encoding="utf-8"))
            if target.exists()
            else tomlkit.document()
        )
    except (OSError, UnicodeDecodeError, TOMLKitError) as exc:
        raise ConfigError(f"could not read {target}: {exc}") from exc
    for key, value in changes.items():
        if value is None:
            doc.pop(key, None)
        else:
            doc[key] = value
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.unlink(missing_ok=True)
    # O_EXCL: a fresh file, so the mode applies (umask can only narrow it).
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _PRIVATE)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(tomlkit.dumps(doc))
        out.flush()
        os.fsync(out.fileno())
    os.replace(temp, target)
    return target


__all__ = ["update_config_toml"]
