"""What a release build bakes into the app: its version, where updates come from, and the public
release key that signs them (``release_info.json``, written by ``scripts/release.py build``)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

INFO_FILE: Final[Path] = Path(__file__).with_name("release_info.json")
SOURCE_ENV: Final[str] = "NOTESMCP_UPDATE_SOURCE"


@dataclass(frozen=True, slots=True)
class ReleaseInfo:
    version: str
    update_source: str | None
    public_key: str


def load_release_info(path: Path = INFO_FILE) -> ReleaseInfo | None:
    """The baked release details, or None in a source checkout (no updates there)."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return ReleaseInfo(
        version=str(found["version"]),
        update_source=os.environ.get(SOURCE_ENV) or found.get("update_source") or None,
        public_key=str(found["public_key"]),
    )


__all__ = ["INFO_FILE", "SOURCE_ENV", "ReleaseInfo", "load_release_info"]
