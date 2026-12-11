"""The legacy Postgres store and its settings are gone from the package."""

from __future__ import annotations

import re
from pathlib import Path

import notesmcp

SRC = Path(notesmcp.__file__).resolve().parent
_LEGACY = re.compile(
    r"adapters[./]postgres|postgres_url|postgres_pool|build_adapter|storage_backend"
)
# config.py names the retired settings to refuse them with their replacement.
_ALLOWED = {Path("config.py")}


def test_no_module_names_the_legacy_store_or_its_settings() -> None:
    hits = [
        str(path.relative_to(SRC))
        for path in sorted(SRC.rglob("*.py"))
        if path.relative_to(SRC) not in _ALLOWED
        and _LEGACY.search(path.read_text(encoding="utf-8"))
    ]
    assert hits == []


def test_the_legacy_package_is_deleted() -> None:
    assert not (SRC / "adapters" / "postgres").exists()
