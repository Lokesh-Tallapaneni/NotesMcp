"""notesmcp-doctor — print resolved settings (redacted) and run migrations."""

from __future__ import annotations

import logging

from notesmcp.bootstrap import _resolve_source_names, build_adapter
from notesmcp.cache.unified import FtsStatus, UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.models import is_local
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
    from notesmcp.sources._registry import all_sources
    from notesmcp.web.routes.settings.sources import _schema_for

    found = set(_GENERIC_SECRET_FIELDS)
    for entry in all_sources():
        schema = _schema_for(entry.name, entry.cls)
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
    if settings.storage_backend in _LOCAL_STORAGE_BACKENDS:
        print(f"  storage_backend={settings.storage_backend}, skipping source health")
        return 0
    names = _resolve_source_names(settings)
    cache = UnifiedCache(path=str(settings.sqlite_path))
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
                stored = await store.list_for(name)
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
    cache = UnifiedCache(path=str(settings.sqlite_path))
    await cache.open()
    try:
        await cache.migrate()
        return await cache.fts_status()
    finally:
        await cache.close()


async def run_doctor() -> int:
    settings = Settings()
    print("== NotesMCP doctor ==")
    for k, v in _redact(settings.model_dump()).items():
        print(f"  {k}: {v}")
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
