"""notesmcp-doctor — print resolved settings (redacted) and run migrations."""

from __future__ import annotations

import sqlite3
import sys

from notesmcp.bootstrap import build_adapter
from notesmcp.config import Settings

_SECRET_FIELDS = {"api_key", "token", "password", "connection_string"}


def _redact(d: dict[str, object]) -> dict[str, object]:
    return {k: ("***" if k in _SECRET_FIELDS else v) for k, v in d.items()}


def run_doctor() -> int:
    settings = Settings()
    print("== NotesMCP doctor ==")
    for k, v in _redact(settings.model_dump()).items():
        print(f"  {k}: {v}")
    adapter = build_adapter(settings)
    try:
        conn = sqlite3.connect(settings.sqlite_path)
        versions = sorted(r[0] for r in conn.execute("SELECT version FROM _schema_version"))
        conn.close()
        print(f"  schema versions: {versions}")
        print("OK")
        return 0
    finally:
        adapter.close()


def main() -> None:
    sys.exit(run_doctor())
