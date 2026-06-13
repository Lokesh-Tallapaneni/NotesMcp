"""notesmcp-doctor — print resolved settings (redacted) and run migrations."""

from __future__ import annotations

import asyncio
import sys

from notesmcp.bootstrap import build_adapter
from notesmcp.config import Settings

_SECRET_FIELDS = {
    "api_key",
    "token",
    "password",
    "connection_string",
    "postgres_url",
    "github_token",
    "todoist_token",
    "azure_token",
    "notion_token",
    "dropbox_token",
    "s3_secret_access_key",
    "gdrive_token",
}


def _redact(d: dict[str, object]) -> dict[str, object]:
    return {k: ("***" if k in _SECRET_FIELDS else v) for k, v in d.items()}


async def run_doctor() -> int:
    settings = Settings()
    print("== NotesMCP doctor ==")
    for k, v in _redact(settings.model_dump()).items():
        print(f"  {k}: {v}")
    adapter = await build_adapter(settings)
    try:
        versions = await adapter.schema_versions()
        print(f"  schema versions: {versions}")
        print("OK")
        return 0
    finally:
        await adapter.close()


def main() -> None:
    sys.exit(asyncio.run(run_doctor()))
