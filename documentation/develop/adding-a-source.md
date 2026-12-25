# Adding a source

This page shows how to connect NotesMCP to a new service or file store, either as a built-in source in this repository or as a plugin package installed beside it. You need it when you want items from a system NotesMCP does not read yet.

A source is one folder with three files. Discovery finds the folder, so you edit no shared code: no registry list, no route, no settings field.

```mermaid
flowchart LR
    SP[spec.py<br/>ProviderSpec as SPEC] -->|discovered by| REG[registry/discovery.py]
    REG -->|load_source when enabled| SRC[source.py<br/>BaseSource subclass]
    SRC --> CL[client.py<br/>HttpClientBase subclass]
    CL --> API[(The service's API)]
    SRC -->|ProviderContext.store| CACHE[(Unified cache,<br/>this source's rows only)]
```

## Before you start

- Read [Architecture](architecture.md) for where sources sit.
- Look at the closest existing source and follow it. `src/notesmcp/sources/todoist/` is a compact remote source. `tests/registry/fake_provider/` is a complete minimal provider (client, source, spec) that `tests/registry/test_add_provider_rehearsal.py` drives through the whole app; the skeleton below follows it.

## The pieces

| File | What it holds | What it may import |
|---|---|---|
| `sources/<name>/__init__.py` | Nothing. It must stay empty. | |
| `sources/<name>/spec.py` | The `ProviderSpec`, exported as `SPEC` (or `SPECS` for a family of several). | Only the standard library, `notesmcp.registry`, `notesmcp.credentials.schema` and `notesmcp.core.errors`. |
| `sources/<name>/client.py` | The HTTP client, on `notesmcp.adapters.http_base.HttpClientBase`. | `notesmcp.adapters`, `notesmcp.core` |
| `sources/<name>/source.py` | The source class, a subclass of `notesmcp.providers.base.BaseSource`. | `notesmcp.providers`, `notesmcp.adapters`, `notesmcp.registry`, `notesmcp.credentials.schema`, `notesmcp.core`, its own folder |

Discovery (`src/notesmcp/registry/discovery.py`) imports only `<name>/spec.py`, and importing a submodule runs the folder's `__init__.py` first. That is why the package file stays empty and the spec imports nothing heavy: finding the sources must load no provider code or HTTP client. `tests/providers/test_provider_folders.py` checks both rules and also that no source imports another source's folder.

## Step 1: declare the spec

The spec is frozen data the rest of the app reads without importing your code: the name, how rows show it, the credentials it needs, what it can do, and how often it syncs.

```python title="src/notesmcp/sources/acme/spec.py"
"""The acme provider's manifest. Imports nothing heavier than the registry."""

from __future__ import annotations

from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry import Capability, Display, ProviderClass, ProviderSpec, SyncPolicy


def load_acme() -> type[ProviderClass]:
    from notesmcp.sources.acme.source import AcmeSource

    return AcmeSource


ACME_SPEC = ProviderSpec(
    name="acme",
    title="Acme Tasks",
    display=Display(short_code="AC", hide_ref=True),
    credentials=CredentialSchema(
        source="acme",
        title="Acme Tasks",
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_ACME_TOKEN",
                label="API token",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="user",
                env_var="NOTESMCP_ACME_USER",
                label="Your Acme login",
                kind="text",
                required=True,
                help_text="Tasks assigned to this login count as yours.",
            ),
        ),
    ),
    load_source=load_acme,
    capabilities=frozenset({Capability.MARK_DONE, Capability.MARK_UNDONE}),
    sync=SyncPolicy(stale_secs=600, ratelimit_floor=5),
)
SPEC = ACME_SPEC

__all__ = ["ACME_SPEC", "SPEC"]
```

`ProviderSpec` checks itself when it is built and raises `ConfigError` on any of these:

| Field | Rule |
|---|---|
| `name` | Matches `^[a-z][a-z0-9_]{1,23}$` and is not one of `blob`, `sqlite`, `postgres`, `all`, `none`. It is stored in every item and credential, so it never changes. `local` belongs to the built-in local storage. |
| `title` | 1 to 40 characters of plain text, no `<` or `>`. |
| `display` | `Display(short_code=...)`: two characters `A-Z` or `0-9`, unique across all sources. `hide_ref=True` when the provider's ids are not references a person would quote. |
| `credentials` | A `CredentialSchema` whose `source` and `title` equal the spec's. Every field of kind `secret` has an environment variable starting with `NOTESMCP_<NAME>_`. Field kinds are `secret`, `text` and `list`; an optional `validate` callable checks a value before it is saved. |
| `load_source` | A function that imports and returns the source class. It runs only when the source is used. |
| `sync` | `SyncPolicy(stale_secs=..., ratelimit_floor=...)`, both non-negative. `stale_secs` is how old the cache may get before a background sync; `ratelimit_floor` is how many requests to keep in reserve (0 for an API that reports no limit). |
| `capabilities` | Optional abilities, from the table below. |
| `webhook` | A `WebhookSpec(delivery_header=...)`, required exactly when `Capability.WEBHOOK` is declared. Its `secret_field` (default `webhook_secret`) must be one of the credential keys. |
| `kind` | `SourceKind.SERVICE` (default) or `SourceKind.FILE_FEED`. A file feed is read-only and may declare no write capability. |
| `order` | Display order, lower first. A spec without one sorts after the built-ins. |
| `family` | Set when several specs share one cache and stale setting, as Dropbox, S3 and Google Drive share `blob`. |
| `load_settings` | Optional: returns a Pydantic model of the provider's own settings, read from `NOTESMCP_<NAME>_<FIELD>`. |
| `item_ref`, `item_ref_pattern` | Optional: how an item's own number reads (`repo#42`) from its external id, and the reverse for search. Without them an item shows this server's number (`#123`). |

### Capabilities

A capability tells the app a write or read is available; the source must then implement every method it maps to. The registry checks this when it loads the class (`check_source_class` in `registry/lookup.py`, run for every enabled source as the server builds its sources): a declared capability without its methods stops startup with a `ConfigError` naming the missing methods, instead of failing as an error on the first write.

| Capability | Methods the source must implement |
|---|---|
| `MARK_DONE` | `mark_done` |
| `MARK_UNDONE` | `mark_undone` |
| `SET_BODY` | `set_body` |
| `SET_DUE` | `set_due` |
| `SET_ASSIGNEE` | `set_assignee` |
| `SET_STATUS` | `set_remote_status` |
| `SET_REPEAT` | `set_repeat`, `format_repeat`, `repeat_label` |
| `LABELS` | `add_remote_label`, `remove_remote_label` |
| `COMMENT_WRITE` | `add_comment` |
| `COMMENT_READ` | `list_comments` |
| `REMOTE_SEARCH` | `search_remote`, `import_remote` |
| `WEBHOOK` | `handle_webhook` |
| `ATTACHMENTS` | `extract_attachments` |
| `FETCH_ATTACHMENT` | `fetch_attachment`, `check_attachment_id` |
| `PEOPLE` | `list_people` |

The signatures are the protocols in `src/notesmcp/providers/contract.py` (`RemoteWriter`, `CommentReadableSource`, `RemoteSearchableSource`, `PeopleSource`, `WebhookAcceptingSource`). `REMOTE_EDITS` in `registry/spec.py` is the set most trackers support; a spec can add to it or remove from it, as Todoist does. A write the spec does not declare reaches the caller as a read-only error, never as a call into your source.

## Step 2: write the client

Build the HTTP client on `HttpClientBase`. The base owns the `httpx.AsyncClient`, the auth probe on open, rate-limit accounting, and the translation of failures: a 5xx becomes `AdapterError`, a 429 becomes `RateLimitedError` and pauses later requests, and an idempotent request that gets a 429 or 5xx is retried once.

```python title="src/notesmcp/sources/acme/client.py"
"""HTTP client for the Acme API, on the shared HttpClientBase."""

from __future__ import annotations

from typing import Any, ClassVar

import httpx

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.core.errors import AdapterError, ConfigError

BASE_URL = "https://acme.example.com"


class AcmeClient(HttpClientBase):
    _BACKEND: ClassVar[str] = "acme"
    _DISPLAY_NAME: ClassVar[str] = "Acme Tasks"

    def __init__(self, *, token: str, request_timeout: float) -> None:
        super().__init__(base_url=BASE_URL, timeout=httpx.Timeout(10.0, read=request_timeout))
        self._token = token

    def _build_auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def _probe_path(self) -> str:
        return "/v1/me"

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            raise ConfigError("acme auth failed")
        super()._interpret_probe_status(resp)

    async def list_tasks(self) -> list[dict[str, Any]]:
        body = await self._json("GET", "/v1/tasks", what="the task list")
        tasks = body.get("tasks") if isinstance(body, dict) else None
        # Fail on a bad entry instead of dropping it: the sync removes every item missing
        # from this list, so a list that lost entries would delete them from the cache.
        if not isinstance(tasks, list) or not all(isinstance(t, dict) for t in tasks):
            raise AdapterError(backend=self._BACKEND, message="task list is not a list of objects")
        # Acme ids are non-empty strings; a missing or null id would become "None" in the sync.
        if not all(isinstance(t.get("id"), str) and t["id"] for t in tasks):
            raise AdapterError(backend=self._BACKEND, message="a task has no id")
        return tasks

    async def post(self, path: str) -> None:
        resp = await self._request("POST", path)
        if resp.status_code >= 300:
            raise AdapterError(backend=self._BACKEND, message=f"{path} got {resp.status_code}")
```

!!! warning "Check ids before they reach a URL"
    An id a caller passes (for example to `import_remote`) ends up in an API path sent with the owner's token. Check its shape before any request and raise `ValidationError(field="external_id", ...)` for anything else, so `../projects/1` cannot point the client at another endpoint. The conformance suite tests this for every source with remote search.

## Step 3: write the source

The source turns the provider's data into rows in the cache. It is given a `ProviderContext` (`providers/context.py`) and nothing else: `ctx.store` reads and writes only this source's rows, `ctx.settings` is its own settings, `ctx.cred(key)` reads a credential, plus a clock, the server's time zone (`ctx.zone`) and a logger.

```python title="src/notesmcp/sources/acme/source.py"
"""AcmeSource: syncs Acme tasks into the unified cache and closes or reopens them."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any, ClassVar

import httpx

from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.base import BaseSource, RateLimitedClient
from notesmcp.providers.context import ProviderContext
from notesmcp.providers.contract import HealthCheck, SyncResult
from notesmcp.providers.item_meta import ItemMeta, Person
from notesmcp.providers.kit import is_assigned_to_me, resolve_or_mint
from notesmcp.providers.sync import in_pages, track_sync
from notesmcp.providers.timestamps import ms_since
from notesmcp.sources.acme.client import BASE_URL, AcmeClient
from notesmcp.sources.acme.spec import ACME_SPEC

logger = logging.getLogger(__name__)


class AcmeSource(BaseSource):
    name = ACME_SPEC.name
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = ACME_SPEC.credentials

    def __init__(self, ctx: ProviderContext) -> None:
        self._store = ctx.store
        self._user = ctx.cred("user")
        self._client = AcmeClient(
            token=ctx.cred("token"), request_timeout=ctx.settings.request_timeout
        )

    @classmethod
    async def from_context(cls, ctx: ProviderContext) -> AcmeSource:
        cls.CREDENTIAL_SCHEMA.validate_required(ctx.creds)
        return cls(ctx)

    @property
    def identity(self) -> str:
        return self._user

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        async with track_sync(self.name, logger) as state:
            await self._client.ensure_open()
            tasks = await self._client.list_tasks()
            # One transaction a page of rows.
            for page in in_pages(tasks):
                async with self._store.transaction():
                    for task in page:
                        await self._upsert(task, identity or self._user)
                state.upserted += len(page)
            # This listing is complete, so anything not in it was deleted upstream.
            removed = await self._store.remove_missing_upstream(str(t["id"]) for t in tasks)
            state.deleted += len(removed)
        if state.synced_at is not None:
            self._last_sync_at = state.synced_at
        self._last_error = state.last_error
        return state.result

    async def _upsert(self, task: dict[str, Any], identity: str) -> None:
        external_id = str(task["id"])
        item_id = await resolve_or_mint(self._store, external_id)
        assignee = task.get("assignee")
        meta = ItemMeta(
            assignee=Person(display_name=assignee, unique_name=assignee) if assignee else None,
            state=task.get("state"),
        )
        await self._store.upsert_item(
            id=item_id,
            external_id=external_id,
            external_url=f"{BASE_URL}/tasks/{external_id}",
            title=str(task.get("title") or ""),
            body=str(task.get("body") or ""),
            is_task=True,
            done=bool(task.get("done")),
            assigned_to_me=is_assigned_to_me(identity, [assignee]),
            raw_payload=json.dumps(meta.payload()),
        )

    def rate_limited_client(self) -> RateLimitedClient:
        return self._client

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {"user": self._user}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._client.ensure_open()
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            return HealthCheck(healthy=False, latency_ms=ms_since(t0), exc_class=type(e).__name__)
        return HealthCheck(healthy=True, latency_ms=ms_since(t0), exc_class=None)

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        await self._client.ensure_open()
        await self._client.post(f"/v1/tasks/{external_id}/close")

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        await self._client.ensure_open()
        await self._client.post(f"/v1/tasks/{external_id}/reopen")

    async def close(self) -> None:
        await self._client.close()
```

What the SDK gives you, so you do not write it again:

| Helper | Where | Use |
|---|---|---|
| `BaseSource` | `providers/base.py` | `sync_state`, `note_sync_failure`, `restore_sync_state`, `identity_matches`, a no-op `close`, and a `handle_webhook` that rejects deliveries. Override `rate_limited_client` to report the client's rate limits, and `status_warnings` for conditions that leave the cache incomplete. |
| `track_sync` | `providers/sync.py` | Times the run and turns a retriable error (`AdapterError`, `ConfigError`, `httpx.HTTPError` by default) into a `failed` result with a safe message, keeping what is already cached. Set `state.partial = True` when the run stopped at its budget with work left; such a run returns `partial` and does not count as a finished sync. |
| `in_pages` | `providers/sync.py` | Slices a long listing into pages of 100, stored one transaction a page. |
| `follow_cursor` | `providers/kit.py` | Walks a cursor-paged list and stops with an `AdapterError` if a cursor repeats or the list passes 10,000 pages. |
| `resolve_or_mint` | `providers/kit.py` | The local id of a provider item, minting one the first time it is seen. |
| `sync_tags` | `providers/kit.py` | Makes a list of names the item's provider labels, keeping tags the user added locally. |
| `is_assigned_to_me` | `providers/kit.py` | The one "assigned to me" comparison every source uses (case-insensitive, trimmed). |
| `RemoteLabelEditor` | `providers/kit.py` | Adds or removes one label where the API only replaces the whole list, under a lock. |
| `ItemMeta`, `Person` | `providers/item_meta.py` | Writes the `raw_payload` keys the cache's assignee, state and type filters read. |

### Sync rules

- `sync(since=None, ...)` resumes from the source's stored checkpoint and moves it forward. A given `since` is a forced re-read from that moment: it neither reads nor moves the checkpoint. Keep checkpoints with `store.checkpoint(key)` and `store.set_checkpoint(key, value)`; the store prefixes the source's name, so keys never clash.
- Call `remove_missing_upstream` only after a run that listed everything the source holds. In an incremental run an item that is missing has not changed; it is not gone.
- Store a page of rows in one `store.transaction()` block. The conformance suite counts the transactions.
- Write the checkpoint last, so a run that fails anywhere re-reads the same changes next time.
- Every write through the store also lands in the change log in the same transaction, and the hooks that follow a sync see what changed. You do nothing extra for that.

## Step 4: enable and try it

1. Set the credentials. Secrets can come from the environment or `config.toml`, or be saved in Settings › Sources, which encrypts them with the master key:

    ```bash
    export NOTESMCP_ACME_TOKEN=YOUR_TOKEN
    export NOTESMCP_ACME_USER=your-login
    ```

2. Start the server with the source enabled. `NOTESMCP_SOURCES` is a comma list; leave it unset to enable every registered source:

    ```bash
    NOTESMCP_SOURCES=local,acme uv run notesmcp --web
    ```

3. Run `uv run notesmcp --doctor` to see the resolved, redacted settings. A source whose required credentials are missing is built as an unconfigured stub and shows as a card waiting for setup, not as an error.

## Step 5: test it

Source tests fake the provider at the HTTP layer with `respx`; they never mock NotesMCP's own classes. Every remote source passes the shared contract in `tests/sources/_conformance.py`. Subclass `SourceConformance` and supply four hooks:

```python title="tests/sources/test_acme_conformance.py"
"""AcmeSource against the shared source contract."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.sources.acme.source import AcmeSource
from tests.providers._context import source_context
from tests.sources._conformance import SourceConformance

_TASKS = [
    {"id": "1", "title": "First", "done": False, "assignee": "your-login"},
    {"id": "2", "title": "Second", "done": True},
]


class TestAcmeConformance(SourceConformance):
    source_name = "acme"
    identity = "your-login"
    expected_external_ids = frozenset({"1", "2"})

    def make_source(self, cache: UnifiedCache) -> Any:
        creds = {"token": "test-token", "user": "your-login"}
        return AcmeSource(source_context(cache, "acme", creds=creds))

    @contextmanager
    def upstream(self) -> Iterator[Any]:
        with respx.mock(base_url="https://acme.example.com", assert_all_called=False) as mock:
            mock.get("/v1/me").mock(return_value=Response(200, json={}))
            mock.get("/v1/tasks").mock(return_value=Response(200, json={"tasks": _TASKS}))
            yield mock

    @contextmanager
    def failing_upstream(self) -> Iterator[Any]:
        with respx.mock(base_url="https://acme.example.com", assert_all_called=False) as mock:
            mock.get("/v1/me").mock(return_value=Response(200, json={}))
            mock.get("/v1/tasks").mock(return_value=Response(500, json={}))
            yield mock
```

The contract checks that a sync writes every upstream item, that a second sync keeps the same item ids, that `sync_state()` reports the finished sync, that one upstream page is stored in one transaction, that a failed sync keeps the cache and reports the error, that `import_remote` refuses an id that is not one (when the source has remote search), and that the source says it is remote.

Add your own tests beside it in `tests/sources/` (or `tests/sources/<name>/` for the client) for each write verb and for anything specific to the provider. Several suites cover every registered source on their own, among them `tests/sources/test_from_context.py`, `tests/registry/` and `tests/aggregator/test_capability_gates.py`; run them too.

For a built-in source, also update the tests that pin today's registry on purpose:

- `tests/registry/test_builtins.py` lists the registered names in order.
- `tests/registry/credential_schema_baseline.json` holds every source's credential keys and environment variables. A changed key would orphan saved encrypted credentials, which is why the baseline is checked in.

Then add a page for the source under [Sources](../sources/index.md).

## Shipping a source as a plugin

A source can also live in its own installed package instead of this repository. NotesMCP reads plugins from the `notesmcp.providers` entry-point group, and only when `NOTESMCP_PLUGINS=1` (also `true`, `yes` or `on`) is set.

1. Put the spec, client and source in your package. The entry point names a module that declares `SPEC` or `SPECS`, exactly like a built-in `spec.py`; its `load_source` imports your source class.
2. Register the entry point in your package's `pyproject.toml`:

    ```toml
    [project.entry-points."notesmcp.providers"]
    acme = "acme_notesmcp.spec"
    ```

3. Install the package into the same environment as NotesMCP and start the server with plugins on:

    ```bash
    NOTESMCP_PLUGINS=1 notesmcp --web
    ```

At startup NotesMCP loads each plugin and checks it like a built-in. Startup stops, naming the plugin, when its module fails to import, when it does not declare `SPEC` or `SPECS`, when its name or short code clashes with another source, or, once the source is enabled and its class is loaded, when it declares a capability without the methods.

!!! danger "A plugin is trusted code"
    A plugin runs inside the server process with the same access as the built-in sources: it can read the database and the decrypted credentials of every source. Install only plugins you would run as this server's own code, and leave `NOTESMCP_PLUGINS` off when you do not need one. See [Security](../deploy/security.md).
