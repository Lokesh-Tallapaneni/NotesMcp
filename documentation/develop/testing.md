# Testing

This page lists the checks every change must pass, how to run them on your machine, and how the test suite is organised. Read it before you open a pull request: CI runs the same gates on every pull request.

## The CI gates

`.github/workflows/ci.yml` runs these jobs on every pull request and on pushes to `main` (or `master`):

| Job | Runs on | What it does |
|---|---|---|
| `test` | Ubuntu and Windows, Python 3.11 and 3.12 | `ruff check`, `ruff format --check`, `mypy`, installs Chromium, then `pytest -n auto`. On Windows the Postgres tests are skipped. |
| `unit-postgres` | Ubuntu, Python 3.12 | The whole suite again with every cache on Postgres 16 in Docker, without the browser tests. |
| `docker-smoke` | Ubuntu | `WITH_PROXY=1 WITH_NGINX=1 LONG_POLL=1 bash deploy/smoke.sh`: builds the deployment image and exercises it. |
| `smoke-postgres` | Ubuntu | `WITH_POSTGRES=1 bash deploy/smoke.sh`: the image against a Postgres container. |

A last job, `CI passed`, succeeds only when all of them did. It is the one check to require on `main`. A new job goes in its `needs` list (`tests/test_ci_summary_check.py` checks that).

Run the same gates locally, from the repository root:

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
```

`mypy` runs in strict mode on the `notesmcp` package (configured in `pyproject.toml`). Ruff uses a line length of 100 and the rule sets `E`, `F`, `I`, `B`, `UP`, `SIM`, `RUF` and `W605`. To fix formatting rather than check it, run `uv run ruff format .`.

## Running pytest

pytest is configured in `pyproject.toml`: `asyncio_mode = "auto"` (write `async def test_...` with no decorator), `--strict-markers`, and a 300-second timeout per test, so a hung test fails with a stack dump instead of stalling the run.

| Task | Command |
|---|---|
| Whole suite | `uv run pytest` |
| Whole suite in parallel | `uv run pytest -n auto` (or a fixed count, such as `-n 6`) |
| One file | `uv run pytest tests/hooks/test_sync_hooks.py` |
| One test | `uv run pytest tests/hooks/test_sync_hooks.py::test_a_switched_off_hook_does_not_run` |
| Without the browser tests | `uv run pytest -n auto --ignore=tests/e2e` |
| Only the browser tests | `uv run pytest tests/e2e` |

### Without Docker, and on Windows

The Postgres tests start a `postgres:16-alpine` container through testcontainers, which needs Docker. Skip them with:

```bash
NOTESMCP_SKIP_POSTGRES=1 uv run pytest -n auto --ignore=tests/e2e
```

Always set `NOTESMCP_SKIP_POSTGRES=1` on Windows, as CI does.

=== "Git Bash or Linux"

    ```bash
    NOTESMCP_SKIP_POSTGRES=1 uv run pytest -n auto
    ```

=== "PowerShell"

    ```powershell
    $env:NOTESMCP_SKIP_POSTGRES = "1"; uv run pytest -n auto
    ```

### The suite on Postgres

By default every test cache is SQLite. To run the suite with every cache on Postgres instead:

```bash
NOTESMCP_TEST_DATABASE=postgres uv run pytest -n auto --ignore=tests/e2e
```

Tests that are about SQLite itself (its query plans, the database file, its upgrades) carry the `sqlite_only(reason)` marker and are skipped there, with their reason.

To use a hosted Postgres instead of Docker, give its URL. Its user must be allowed to create databases, because each test gets its own:

```bash
NOTESMCP_TEST_DATABASE=postgres \
NOTESMCP_TEST_POSTGRES_URL=postgresql://USER:PASS@db.example.com:5432/postgres \
uv run pytest tests/storage
```

!!! tip "Connection limits on hosted plans"
    Each parallel worker opens its own connections. On a hosted plan with a low connection cap, run without `-n`.

### Browser tests

`tests/e2e/` drives the real web dashboard in Chromium through Playwright. Each file carries the `e2e` marker and skips itself when Playwright is not installed. Install the browser once per environment:

```bash
uv run playwright install chromium
```

`tests/web/test_ds_helpers.py` runs the shared page helpers in Node and skips itself when `node` is not installed.

### The deployment smoke test

`deploy/smoke.sh` builds the Docker image and checks it end to end. It needs Linux and Docker. Switch on the extra parts with environment variables:

| Variable | Adds |
|---|---|
| `WITH_PROXY=1` | The compose stack behind Caddy (needs ports 80 and 443 free). |
| `WITH_NGINX=1` | `deploy/nginx.conf.example` in front of the image. |
| `LONG_POLL=1` | A full 60-second agent long-poll through each proxy tested. |
| `WITH_POSTGRES=1` | The image checks against a Postgres 16 container instead of the SQLite file. |

```bash
WITH_PROXY=1 WITH_NGINX=1 LONG_POLL=1 bash deploy/smoke.sh
```

## How the suite is organised

- `tests/` mirrors `src/notesmcp/`: the tests for `src/notesmcp/services/records.py` sit in `tests/services/`, and so on. Fixtures shared by one area live in that folder's `conftest.py`; cross-cutting ones in `tests/conftest.py`.
- Test data files live in `tests/data/`.
- Service and aggregator tests run on a real `UnifiedCache` (in memory, or a SQLite file in `tmp_path`); there is no fake storage. Build a cache with `make_cache` from `tests/databases.py`, which picks SQLite or Postgres from `NOTESMCP_TEST_DATABASE`. `tests/test_no_direct_cache_construction.py` fails if a test builds `UnifiedCache(path=...)` itself.
- Source tests fake the provider at the HTTP layer with `respx`, never by mocking NotesMCP's own classes. Every remote source subclasses `SourceConformance` from `tests/sources/_conformance.py` (see [Adding a source](adding-a-source.md#step-5-test-it)).
- Agent runtimes run `tests/agent_sessions/test_runtime_conformance.py` against fake programs in `tests/agent_sessions/fakes/` (see [Adding an agent runtime](adding-a-runtime.md#test-it)).
- Route and MCP handler tests in `tests/web/` and `tests/mcp_server/` drive the real app through Veloce's `TestClient`. It connects from loopback, so the API-key gate is bypassed unless a test signs in or sends a key on purpose.
- `tests/production/` holds regression tests for production failure modes: shutdown, write contention, migrations from older versions, and similar.
- Tests never read your own `config.toml`. A test about the config file turns it back on with the `config_toml` fixture.

### Writing a test

- One behaviour per test, named for that behaviour (`test_a_failed_sync_keeps_the_cache`).
- Use `@pytest.mark.parametrize` for input variations, not a loop inside the test.
- Use fixtures, not setup methods, and scope them as narrowly as you can.
- A bug fix comes with a regression test that fails on the code before the fix.
- Cover the failure paths and edge cases, not only the happy path.

## Guard tests worth knowing

Some tests read the code or walk the whole app instead of testing one function. They catch whole classes of mistakes, and they cover new code automatically. When one fails, fix the code it points at.

| Test | What it catches |
|---|---|
| `tests/test_layer_imports.py` | An import that crosses a layer boundary (for example a route importing the cache, or a hook importing a source). See [Architecture](architecture.md#the-tests-that-hold-the-layers-apart). |
| `tests/web/test_route_layout.py` | A route path that repeats the API prefix, an API route declared in a page module, an unmounted API module, a path segment that is not lowercase kebab-case, a handler not named `verb_noun`. |
| `tests/web/test_fenced_key_leaks.py` | Data leaking to a key fenced to some projects. It walks every route, and every MCP tool, as a fenced key: reads must leak nothing, foreign ids must look missing, counts must match the fence. |
| `tests/web/test_every_write_route_validates.py` | A write route that answers a wrong JSON type with a 500. It walks the live OpenAPI description, sends a number for every text field and the text "yes" for every true/false field, and expects a 4xx. A new route is covered without editing the test. |
| `tests/security/test_actions.py` | A route that belongs to no action group and is not marked server-wide. |
| `tests/cache/test_fenced_cache.py` | A new `items` query in `cache/` that is neither fenced nor listed. |
| `tests/storage/test_schema_parity.py` | A migration added to one database backend but not the other. |
| `tests/test_api_prefix_once.py` | A literal `/api/v1` written outside `core/paths.py`. |
| `tests/mcp_server/test_listing_budget.py` | A `tools/list` answer that grew past its size cap. |
| `tests/registry/test_provider_names_ratchet.py` | A new mention of a provider name (GitHub, Notion, Todoist, ...) in shared code outside `sources/` and `adapters/`. Each file's count is pinned in a baseline and may only go down. |
| `tests/web/test_clients_match_the_server.py` | A path the Android app (`Endpoints.kt`) or the web pages (`static/api.js`) call that is no longer a server route. |
| `tests/web/test_android_fixtures_match_the_server.py` | A field in a recorded Android fixture (`android/fixtures/*.json`) that the live route no longer sends. |

The UI rules for web pages are enforced by `tests/web/test_interaction_rules.py`, `tests/web/test_shell_declutter.py`, `tests/web/test_markdown.py` and `tests/web/test_ds_helpers.py`. When you add a UI rule, extend those tests.
