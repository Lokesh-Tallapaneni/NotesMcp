"""Local notes: this server's own store. Imports nothing heavier than the registry."""

from __future__ import annotations

from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry.spec import Display, ProviderClass, ProviderSpec, SyncPolicy


def load_local() -> type[ProviderClass]:
    from notesmcp.sources.local.source import LocalSource

    return LocalSource


LOCAL_SPEC = ProviderSpec(
    order=0,
    name="local",
    title="Local notes",
    display=Display(short_code="MD"),
    credentials=CredentialSchema(source="local", title="Local notes", fields=()),
    load_source=load_local,
    sync=SyncPolicy(stale_secs=0, ratelimit_floor=0),
)
SPEC = LOCAL_SPEC

__all__ = ["LOCAL_SPEC", "SPEC"]
