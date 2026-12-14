"""notesmcp-doctor — print resolved settings (redacted) and run migrations."""

from __future__ import annotations

import logging

from notesmcp.bootstrap import cache_for, resolve_source_names
from notesmcp.config import Settings
from notesmcp.core.errors import CredentialsUnreadableError, NotesMCPError
from notesmcp.core.models import is_local
from notesmcp.credentials.master_key import describe_existing as describe_master_key
from notesmcp.credentials.master_key import read_existing as read_existing_master_key
from notesmcp.credentials.store import CredentialStore
from notesmcp.credentials.trial import trial_health_check
from notesmcp.storage.contract import Backend
from notesmcp.storage.url import describe

logger = logging.getLogger(__name__)

_GENERIC_SECRET_FIELDS = frozenset(
    {"api_key", "token", "password", "connection_string", "database_url"}
)


def secret_fields() -> frozenset[str]:
    """Settings keys whose values must never be printed.

    Derived from every registered source's credential schema (fields of kind ``secret``), so a
    new source's token is redacted without anyone remembering to list it here.
    """
    from notesmcp.services.sources import credential_schema_for
    from notesmcp.sources._catalog import all_sources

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


async def _check_sources(settings: Settings) -> int:
    """Probe each resolved source through its ``health_check`` (the credentials trial harness).

    Returns the count of unhealthy sources. Locked credential store skips
    the per-source probes entirely (informational only, not a failure).
    """
    print("== Source health ==")
    names = resolve_source_names(settings)
    cache = cache_for(settings)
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
                result = await trial_health_check(name, creds, cache=cache, settings=settings)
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


async def _check_unified_database(settings: Settings) -> int:
    """Open the database the server itself uses, report it, and prove it can take a write.

    Returns the number of problems found.
    """
    print("== Database ==")
    database = settings.database()
    print(f"  database: {describe(database)}")
    place = settings.sqlite_path if database.backend is Backend.SQLITE else describe(database)
    cache = cache_for(settings)
    try:
        await cache.open()
        await cache.migrate()
        print(f"  schema versions: {await cache.list_schema_versions()}")
        fts = await cache.get_fts_status()
        print(f"  search index: {fts.indexed} of {fts.items} items indexed")
        write_problem = await cache.verify_write_path()
    except (OSError, NotesMCPError) as exc:
        print(f"FAIL: cannot open or migrate the database at {place}: {exc}")
        return 1
    finally:
        await cache.close()
    if write_problem is not None:
        if database.backend is Backend.SQLITE:
            advice = (
                f"If it holds no data, delete {settings.sqlite_path} (and its -wal and -shm files) "
                "and run the doctor again; otherwise restore a backup (see `notesmcp --backup`)."
            )
        else:
            advice = "Restore the database from your Postgres host's backup or snapshot."
        print(f"FAIL: the database cannot take a write ({write_problem}). {advice}")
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
    if await _check_unified_database(settings):
        return 1
    failures = await _check_sources(settings)
    if failures:
        print(f"FAIL: {failures} source(s) unhealthy")
        return 1
    print("OK")
    return 0


# Entry point lives in ``notesmcp.entrypoint:main`` — invoke via
# ``notesmcp --doctor``. ``run_doctor`` is imported by entrypoint._run_doctor.
