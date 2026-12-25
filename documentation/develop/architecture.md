# Architecture

This page explains how the NotesMCP server is built, layer by layer, so you know where a change belongs before you write it. Read it before your first pull request; the tests named here fail the build when code lands in the wrong layer.

## The big picture

NotesMCP is one Python process. The web dashboard, the REST API, the Android app and every MCP client talk to the same routes, which call services, which reach the data through the aggregator and the unified cache. Sources sync their own systems into that one database.

```mermaid
flowchart TD
    subgraph Clients
        B[Browser dashboard]
        P[Android app]
        M[MCP clients<br/>stdio or /mcp]
    end
    E[Entry<br/>entrypoint.py, bootstrap.py]
    R[Routes<br/>web/api, web/pages]
    MS[MCP surface<br/>mcp_surface.py]
    S[Services<br/>services/]
    A[Aggregator<br/>AggregatorService]
    H[Hooks and jobs<br/>hooks/]
    SRC[Sources<br/>sources/ on the provider SDK]
    C[Unified cache<br/>cache/]
    D[(Database contract<br/>SQLite or Postgres)]
    X[External systems<br/>GitHub, Todoist, Notion, ...]

    B --> R
    P --> R
    M --> MS --> R
    E --> R
    R --> S --> A
    A --> C
    A --> SRC
    A --> H
    SRC --> X
    SRC -- own rows only --> C
    C --> D
```

## Layers, outermost first

### Entry

`src/notesmcp/entrypoint.py` parses the command line, picks the event-loop policy and the transport. `src/notesmcp/bootstrap.py` (`build_service`) opens the cache, builds the sources and returns the `AggregatorService` together with the `MasterKey`.

Both modes build the same app with `web.app.create_app()`. The only difference is how MCP is mounted: `app.mount_mcp(transport="stdio")` for `notesmcp`, and `transport="http"` at `/mcp` for `notesmcp --web`.

!!! note "Windows event loops"
    The stdio server needs the Proactor event loop on Windows, while `--web` switches to the Selector loop that the Postgres driver (psycopg 3) needs. That is why the stdio server refuses a Postgres database on Windows (`check_stdio_database`); its message points you to `--web` with the `--mcp-bridge` relay, or to WSL.

### Routes and pages

The framework is Veloce (`veloceframework`), which has a FastAPI-style API: `APIRouter`, `Depends`, `Body`.

- Every JSON route lives in `src/notesmcp/web/api/<domain>.py`. `web/api/__init__.py` finds each public module by scanning and mounts its routers once: `routers` under `API_PREFIX` (`/api/v1`), `ui_routers` under `UI_PREFIX` (`/api/ui`), and `root_routers` at `/` (inbound webhooks and the desktop app's controls). Route paths in a module leave the prefix out.
- HTML page shells live in `src/notesmcp/web/pages/`. They declare no API routes; their data comes from the API.
- Page read models (`today/view`, `tasks/view`, `items/{id}/view`, the navigation, the palette, the tree and others) sit under `/api/ui`. Only the web pages and the Android app read them, and they are never MCP tools.
- Build this server's URLs with the helpers in `src/notesmcp/core/paths.py` (`API_PREFIX`, `item_page_url`, `attachment_file_url`, and so on), never with a literal `/api/v1`.

A route does four things only: check the caller's scope, parse the input, call a service, and shape the response. Response shapers live in `src/notesmcp/web/serialization.py`.

The path scheme is written down at the top of `web/api/__init__.py`: collections are plural kebab-case nouns, a command on one resource is `POST /<collection>/{id}/<verb>`, a command on many is `POST /<collection>/bulk`, and handler names are `verb_noun`.

### The MCP surface is the routes

There is no separate tool layer. A route marked `expose_as_mcp_tool=True` is also an MCP tool, and its handler name is the tool's name. Veloce publishes those routes through `mount_mcp`. So you add an operation once, as a route, and both the REST API and MCP get it.

`src/notesmcp/mcp_surface.py` only decides which tools are published (the `NOTESMCP_MCP_TOOLSET` setting: `full`, `core` or `search`) and checks a caller's arguments and actions. The `serverInfo.instructions` text agents receive is in `src/notesmcp/agents/mcp_instructions.py`.

!!! warning "A handler name is a public contract"
    The handler name is the MCP tool name and also the action a fenced API key stores. Renaming one breaks agents and stored keys, so an existing name changes only together with a migration of the stored key actions.

### Services

`src/notesmcp/services/` holds the logic behind the routes, one module per domain (items, records, attachments, saved views, agent chats, export, and so on). Services take the `AggregatorService` and return plain results; they never import the web layer or the HTTP framework.

Conventions for new service code, because Android and agents read these names:

- `get_*` returns one object, `list_*` a paged list with filter arguments, `search_*` answers a text query, and `*_view` builds a page read model.
- A new list answers with `items` plus `next_cursor`, and `total` when it is cheap to count.
- Return a frozen dataclass or a `TypedDict`, not a raw cache row, so renaming a column cannot change the API by accident.

### Aggregator

`AggregatorService` (`src/notesmcp/aggregator/service.py`) is the handle routes and services hold. It fans reads and writes across the enabled sources and owns:

- a lock per source, so two syncs of one source never overlap;
- on-access sync and the background sync loop;
- bulk operations;
- the event bus behind the live updates (SSE and WebSocket);
- the hook runner (`aggregator/hook_runner.py`) and the scheduled jobs (`aggregator/scheduled_jobs.py`).

Every item write passes one gate, `aggregator/write_gate.py`: agent rules, the item lock, a fresh read of the row and the change-log entry.

### Sources and the provider SDK

Each source is a folder in `src/notesmcp/sources/` (local, github, notion, azure, todoist, and blob for Dropbox, Amazon S3 and Google Drive). A source builds on the provider SDK in `src/notesmcp/providers/`: `contract.py` defines `SourceProvider` and the optional capability protocols, and `base.py`, `kit.py` and `sync.py` give it shared behaviour. A source never sees the whole cache; it gets a `ProviderContext` whose store reads and writes only its own rows. [Adding a source](adding-a-source.md) walks through it.

Shared code must not gain new mentions of a specific provider. `tests/registry/test_provider_names_ratchet.py` counts provider names in shared code (outside `sources/` and `adapters/`) against a per-file baseline and fails if any count grows; the existing counts may only go down.

### Unified cache

`src/notesmcp/cache/unified.py` (`UnifiedCache`) is one database holding every source's items, plus credentials, API keys, app settings, agent messaging and search. Items have the natural key `source` plus `external_id`.

- Writes run on one writer connection, inside `transaction()` blocks or methods marked `@writes`.
- Each read outside a block borrows its own reader connection, so another request's open cursor never pins the snapshot a read sees.
- Agent messaging, chats, groups and sessions are their own repository (`cache.agents`, `cache/agents.py`), and records theirs (`cache.records`, `cache/records.py`). A new domain becomes a repository on `CacheRepository` (`cache/_host.py`), never a new mixin on `UnifiedCache` (`tests/cache/test_cache_domains.py`).

### Storage: the Database contract

The cache does not talk to SQLite or Postgres directly. It writes SQL once against the `Database` protocol in `src/notesmcp/storage/contract.py`, and two drivers implement it:

| | SQLite | Postgres |
|---|---|---|
| Driver | `storage/sqlite/driver.py` | `storage/postgres/driver.py` |
| Migrations | `storage/sqlite/migrations/` | `storage/postgres/migrations/` |
| Search | `storage/sqlite/search.py` (FTS5) | `storage/postgres/search.py` |
| Chosen by | the default (`NOTESMCP_SQLITE_PATH`) | `NOTESMCP_DATABASE_URL` naming a Postgres 16+ database |

Migrations are numbered SQL files (`NNNN_name.sql`), run by `storage/migrations.py`. Every migration lands in both folders with the same number: `tests/storage/test_schema_parity.py` migrates a fresh database on each backend and compares tables, keys, indexes, defaults, CHECKs and triggers. `notesmcp db copy` (`db_copy.py`, `storage/copy.py`) moves everything between the two backends.

### Security

- An API-key middleware gates `/api/v1/*` and `/mcp`. A key has a scope (read, write or admin) and may be fenced to some projects and action groups (`security/actions.py`, `core/fence.py`).
- Every read for a fenced caller goes through `UnifiedCache.get_fenced_copy`, reached through `aggregator/caller_cache.py`. Writes check the fence with `project_for_write` (`aggregator/write_gate.py`) and `require_project`.
- The master key (from the environment, the `master.key` file, or generated) encrypts saved credentials with Fernet.

See [Security](../deploy/security.md) for the operator's view.

### Core

`src/notesmcp/core/` is models, errors, ids, the clock and pure helpers. It must not import any layer above it, and it has no network or crypto stack.

## Process model

NotesMCP runs as one process with one worker by design: SQLite in WAL mode, in-process `asyncio.Lock`s and wake-ups. A stdio session may open the same SQLite file beside a running `--web` server, but only one process per database runs the timed syncs and scheduled jobs. `Database.claim_background_work` decides which one, using a lock file beside the database on SQLite (`<db>.background.lock`) and the server's advisory lock on Postgres. Every process asks again on each tick, so another takes over when the holder exits.

## How a request flows

```mermaid
sequenceDiagram
    participant Client as Client (browser, phone or MCP)
    participant MW as API-key middleware
    participant Route as Route (web/api)
    participant Svc as Service
    participant Agg as AggregatorService
    participant Cache as Unified cache
    participant Src as Source

    Client->>MW: request with an API key
    MW->>Route: caller identity and fence
    Route->>Route: check scope, parse input
    Route->>Svc: call
    Svc->>Agg: read or write
    Agg->>Cache: fenced read, or write through the write gate
    Agg-->>Src: remote write when the source declares the capability
    Agg-->>Svc: result
    Svc-->>Route: dataclass or TypedDict
    Route-->>Client: shaped JSON (REST) or tool result (MCP)
```

## The tests that hold the layers apart

These tests read the source code and fail the build when a rule is broken. When one fails, move the code to the right layer rather than editing the test.

| Test | What it enforces |
|---|---|
| `tests/test_layer_imports.py` | Services never import `web`, `desktop` or the HTTP framework; routes and pages never import the cache or adapters; core imports no layer above it; the cache never imports security, services, web, aggregator, sources, hooks or credentials; hooks import none of the layers they are not given; no new import of another package's private module. |
| `tests/services/test_service_layer.py` | Routes never reach `agg.cache` directly; services do not import `web`. |
| `tests/web/test_route_layout.py` | Route paths leave the prefix out, pages declare no API routes, every API module is mounted, path segments are lowercase kebab-case, handlers are `verb_noun`. |
| `tests/web/test_ui_prefix.py` | Page read models stay under `/api/ui` and are never MCP tools. |
| `tests/test_api_prefix_once.py` | The API prefix is written once, in `core/paths.py`; everything else imports it (a short allow-list covers text that only describes routes, and Todoist's own `/api/v1`). |
| `tests/cache/test_cache_domains.py` | New cache domains are repositories, not mixins. |
| `tests/cache/test_fenced_cache.py` | Every new `items` query in `cache/` is fenced or explicitly listed. |
| `tests/security/test_actions.py` | Every route belongs to an action group or is server-wide. |
| `tests/web/test_fenced_key_leaks.py` | Walks every route, and every MCP tool, as a fenced key and checks nothing outside the fence leaks. |
| `tests/storage/test_schema_parity.py` | The SQLite and Postgres schemas stay the same. |
| `tests/providers/test_sdk_imports.py` | The provider SDK imports only what a provider may import. |
| `tests/providers/test_provider_folders.py` | Source folders stay light to discover and never import each other. |
| `tests/mcp_server/test_listing_budget.py` | Caps the size of the `tools/list` answer. |

[Testing](testing.md#guard-tests-worth-knowing) lists more guard tests, including the ones for write validation and the Android contract.
