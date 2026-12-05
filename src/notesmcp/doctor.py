"""notesmcp-doctor — print resolved settings (redacted) and run migrations."""

from __future__ import annotations

import logging
import sqlite3

from notesmcp.bootstrap import _resolve_source_names, build_adapter
from notesmcp.cache.unified import FtsStatus, UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, CredentialsUnreadableError
from notesmcp.core.models import is_local
from notesmcp.credentials.master_key import describe_existing as describe_master_key
from notesmcp.credentials.master_key import read_existing as read_existing_master_key
from notesmcp.credentials.store import CredentialStore
from notesmcp.credentials.trial import trial_health_check

logger = logging.getLogger(__name__)

_GENERIC_SECRET_FIELDS = frozenset(
    {"api_key", "token", "password", "connection_string", "postgres_url"}
)


def secret_fields() -> frozenset[str]:
    """Settings keys whose values must never be printed.

    Derived from every registered source's credential schema (fields of kind ``secret``), so a
    new source's token is redacted without anyone remembering to list it here.
    """
    from notesmcp.services.sources import credential_schema_for
    from notesmcp.sources._registry import all_sources

    found = set(_GENERIC_SECRET_FIELDS)
    for entry in all_sources():
        schema = credential_schema_for(entry.name, entry.cls)
        if schema is None:
            continue
        for f in schema.fields:
            if f.kind == "secret":
                found.add(f.env_var.removeprefix("NOTESMCP_").lower())
    return frozenset(found)


def _redact(d: dict[str, object]) -> dict[str, object]:
    secrets = secret_fields()
    return {k: ("***" if k in secrets else v) for k, v in d.items()}


_LOCAL_STORAGE_BACKENDS = frozenset({"sqlite", "postgres"})


async def _check_sources(settings: Settings) -> int:
    """Probe each resolved source via the credentials/trial harness.

    Returns the count of unhealthy sources. Locked credential store skips
    the per-source probes entirely (informational only, not a failure).
    """
    print("== Source health ==")
    # sqlite/postgres backends own the items table at sqlite_path with a
    # schema that conflicts with UnifiedCache. There is no credential store
    # in those deployments anyway, so source probes do not apply.
    if not settings.sources and settings.storage_backend in _LOCAL_STORAGE_BACKENDS:
        print(f"  storage_backend={settings.storage_backend}, skipping source health")
        return 0
    names = _resolve_source_names(settings)
    cache = UnifiedCache(
        path=str(settings.sqlite_path), keep_migration_backups=settings.migration_backups_keep
    )
    await cache.open()
    await cache.migrate()
    try:
        master_key = read_existing_master_key()
        store = CredentialStore(cache=cache, master_key=master_key)
        if store.is_locked:
            print("  credentials locked, skipping source health")
            return 0
        failures = 0
        for name in names:
            creds: dict[str, str | None]
            if is_local(name):
                creds = {}
            else:
                try:
                    stored = await store.list_for(name)
                except CredentialsUnreadableError:
                    failures += 1
                    print(
                        f"  {name}: FAIL: its saved credentials cannot be read with this "
                        "master key; enter them again in Settings"
                    )
                    continue
                if not stored:
                    print(f"  {name}: not configured")
                    continue
                creds = dict(stored.items())
            try:
                result = await trial_health_check(name, creds, cache=cache)
            except Exception as exc:
                failures += 1
                print(f"  {name}: FAIL: {type(exc).__name__}")
                continue
            if result.healthy:
                print(f"  {name}: ok ({result.latency_ms}ms)")
            else:
                failures += 1
                print(f"  {name}: FAIL: {result.exc_class} ({result.latency_ms}ms)")
        return failures
    finally:
        await cache.close()


async def _check_search_index(settings: Settings) -> FtsStatus | None:
    """FTS coverage of the unified cache, or None when there is no unified database yet."""
    if not settings.sqlite_path.exists():
        return None
    cache = UnifiedCache(
        path=str(settings.sqlite_path), keep_migration_backups=settings.migration_backups_keep
    )
    await cache.open()
    try:
        await cache.migrate()
        return await cache.fts_status()
    finally:
        await cache.close()


async def _check_unified_database(settings: Settings) -> int:
    """Open the database the server itself uses, report it, and prove it can take a write.

    Returns the number of problems found. The legacy single-backend adapter must never touch this
    file: it records its own migration 1 there and the server's schema is then left half built.
    """
    print("== Database ==")
    cache = UnifiedCache(
        path=str(settings.sqlite_path), keep_migration_backups=settings.migration_backups_keep
    )
    try:
        await cache.open()
        await cache.migrate()
        print(f"  schema versions: {await cache.schema_versions()}")
        fts = await cache.fts_status()
        print(f"  search index: {fts.indexed} of {fts.items} items indexed")
        write_problem = await cache.verify_write_path()
    except (OSError, sqlite3.Error, AdapterError) as exc:
        print(f"FAIL: cannot open or migrate the database at {settings.sqlite_path}: {exc}")
        return 1
    finally:
        await cache.close()
    if write_problem is not None:
        print(
            f"FAIL: the database cannot take a write ({write_problem}). If it holds no data, "
            f"delete {settings.sqlite_path} (and its -wal and -shm files) and run the doctor "
            "again; otherwise restore a backup (see `notesmcp --backup`)."
        )
        return 1
    if not fts.in_sync:
        print("FAIL: search index is out of sync; run `notesmcp --reindex`")
        return 1
    return 0


def _report_master_key() -> None:
    """Say where the master key lives and what losing it costs; never print the key itself."""
    print("== Master key ==")
    found = describe_master_key()
    if found is None:
        print("  none yet: one is created the first time the server starts")
    elif found.source == "env":
        print("  held in the NOTESMCP_MASTER_KEY environment variable")
    else:
        print(f"  stored in {found.path}")
    for line in (
        "  Keep a copy outside this computer's data folder, for example in a password manager.",
        "  Saved source credentials are encrypted with it: if it is lost they cannot be read and",
        "  must be entered again. Notes, tasks, API keys and the sign-in password do not depend on",
        "  it, and a changed key signs every browser out.",
    ):
        print(line)


async def run_doctor() -> int:
    settings = Settings()
    print("== NotesMCP doctor ==")
    for k, v in _redact(settings.model_dump()).items():
        print(f"  {k}: {v}")
    _report_master_key()
    if settings.storage_backend != "postgres":
        # Every other setup runs on the unified cache; inspect that, never a legacy adapter.
        if await _check_unified_database(settings):
            return 1
    else:
        # Legacy Postgres schema check until the Postgres store gets its own (WP9).
        adapter = await build_adapter(settings)
        try:
            versions = await adapter.schema_versions()
            print(f"  schema versions: {versions}")
        finally:
            await adapter.close()
        fts = await _check_search_index(settings)
        if fts is not None:
            print(f"  search index: {fts.indexed} of {fts.items} items indexed")
            if not fts.in_sync:
                print("FAIL: search index is out of sync; run `notesmcp --reindex`")
                return 1
    failures = await _check_sources(settings)
    if failures:
        print(f"FAIL: {failures} source(s) unhealthy")
        return 1
    print("OK")
    return 0


# Entry point lives in ``notesmcp.entrypoint:main`` — invoke via
# ``notesmcp --doctor``. ``run_doctor`` is imported by entrypoint._run_doctor.
