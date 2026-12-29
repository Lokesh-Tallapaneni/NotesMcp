# Develop NotesMCP

This section is for people who change NotesMCP itself: fix a bug, add a source or an agent runtime, write a hook, or work on the web pages. It covers getting a working checkout, how the code is laid out, and the checks every change must pass.

If you only want to run NotesMCP, start with [Install](../getting-started/install.md) instead.

To send a change, read [CONTRIBUTING.md](https://github.com/Lokesh-Tallapaneni/NotesMcp/blob/main/CONTRIBUTING.md) first.

## What you need

| Tool | Why |
|---|---|
| Python 3.11 or newer | The package requires `>=3.11`; CI runs 3.11 and 3.12. |
| [uv](https://docs.astral.sh/uv/) | Installs the locked dependencies (`uv.lock` is committed) and runs every command. |
| Git | The privacy hooks run as Git hooks. |
| Docker (optional) | The Postgres tests start a Postgres 16 container through testcontainers, and `deploy/smoke.sh` builds the image. Without Docker, skip them with `NOTESMCP_SKIP_POSTGRES=1`. |
| Node.js (optional) | `tests/web/test_ds_helpers.py` runs the page helpers in Node; it skips itself when `node` is not installed. |

## Set up a checkout

1. Clone the repository and change into it.
2. Install the package with its development extras (test tools, mypy, ruff, Playwright, pre-commit, the Postgres driver, testcontainers and the desktop app's packages):

    ```bash
    uv sync --extra dev
    ```

3. Install the browser the end-to-end tests drive. Do this once per environment:

    ```bash
    uv run playwright install chromium
    ```

    On a fresh Linux machine, add `--with-deps` so Playwright also installs Chromium's system libraries, as CI does.

4. Install the privacy hooks. Do this once per clone:

    ```bash
    sh .githooks/install.sh
    ```

    The hooks block commits and pushes that carry personal details, remote-access details or phone numbers, and the pre-push hook refuses any push to `main` or `master`. The installer also creates a local denylist at `~/.config/notesmcp/personal-denylist.txt`. Add your own names, e-mail addresses and host names there; the file is never committed. `.githooks/README.md` explains what is blocked and how to allow a genuine placeholder.

5. Check that everything works by running the same gates CI runs. See [Testing](testing.md#the-ci-gates).

!!! note "Lint before you commit"
    The repository also has a `.pre-commit-config.yaml` (ruff with `--fix`, ruff-format, mypy on `src/`, detect-secrets and a CSS formatter). Run all of it on demand with `uv run pre-commit run --all-files`.

To audit every tracked file with the privacy scanner, not only staged changes:

```bash
python .githooks/personal_scan.py tree
```

## Run the app from your checkout

One program, `notesmcp`, picks its mode by flag:

```bash
uv run notesmcp            # stdio MCP server (what MCP clients spawn)
uv run notesmcp --web      # web server: dashboard, REST API, /mcp over HTTP, SSE and WebSocket
uv run notesmcp --doctor   # print the resolved settings (redacted), run migrations, exit
```

`--web` listens on `127.0.0.1:8765` by default. In a fresh setup, calls from the same computer (loopback) are trusted without an API key, so you can open the web dashboard and call the API directly; [Security](../deploy/security.md) explains when that trust is narrowed.

!!! tip "Keep development data apart"
    Point a development server at its own database and config folder so it never touches your real notes:

    ```bash
    NOTESMCP_DATABASE_URL=sqlite:///dev.db NOTESMCP_SQLITE_PATH=dev.db NOTESMCP_CONFIG_DIR=./dev-config uv run notesmcp --web
    ```

    Set both: a `NOTESMCP_DATABASE_URL` in your shell or a `.env` file wins over `NOTESMCP_SQLITE_PATH`, so the server would open that database instead, and when the two name different SQLite files the server refuses to start ("set one of them").

    To fill such a server with realistic, repeatable data, run `scripts/seed_realistic.py` against it, for example `uv run python scripts/seed_realistic.py --base-url http://127.0.0.1:8765 --items 300`. It writes through the HTTP API from loopback, so use it only on a throwaway server; it refuses to run against a server that already holds items.

See the [CLI reference](../reference/cli.md) for every flag and the [settings reference](../reference/settings.md) for every `NOTESMCP_*` variable.

## How the repository is laid out

| Path | What it holds |
|---|---|
| `src/notesmcp/` | The Python package (the server, web dashboard and MCP surface). |
| `src/notesmcp/web/` | Routes (`api/`), page shells (`pages/`), templates, static files and response shaping. |
| `src/notesmcp/services/` | The logic behind the routes, one module per domain. |
| `src/notesmcp/aggregator/` | `AggregatorService`: fans reads and writes across sources, runs syncs, hooks and jobs. |
| `src/notesmcp/cache/` | The unified cache: every table, behind repositories and mixins. |
| `src/notesmcp/storage/` | The `Database` contract and its SQLite and Postgres drivers, with their migrations. |
| `src/notesmcp/providers/` | The provider SDK a source builds on. |
| `src/notesmcp/sources/` | One folder per source (local, github, notion, azure, todoist, blob). |
| `src/notesmcp/registry/` | Provider manifests (`ProviderSpec`) and discovery. |
| `src/notesmcp/hooks/` | Hooks and scheduled jobs, one file each. |
| `src/notesmcp/agent_sessions/` | Agents NotesMCP runs itself, with one folder per runtime under `runtimes/`. |
| `src/notesmcp/security/`, `src/notesmcp/credentials/` | API keys, fences, the master key and encrypted credentials. |
| `src/notesmcp/core/` | Models, errors, ids, the clock and other pure helpers. |
| `tests/` | The test suite; it mirrors `src/notesmcp/`. |
| `android/` | A copy of the Android client (Kotlin, Jetpack Compose). |
| `deploy/` | Docker image, compose files, proxy examples and `smoke.sh`. |
| `documentation/` | This site (MkDocs Material). |

## Where to go next

- [Architecture](architecture.md): the layers, outermost first, and the tests that hold them apart.
- [Adding a source](adding-a-source.md): connect a new service or file store.
- [Adding an agent runtime](adding-a-runtime.md): let NotesMCP run another agent CLI.
- [Hooks and scheduled jobs](hooks-jobs.md): run code after a sync, on a connect, on a body write, or on a timer.
- [Testing](testing.md): the CI gates, how the suite is organised, and the guard tests worth knowing.

## Working on this documentation

The site's pages live in `documentation/` and its configuration in `mkdocs.yml`. Preview it locally with the `docs` extra:

```bash
uv run --extra docs mkdocs serve
```

Every push to `main` publishes the site to GitHub Pages (`.github/workflows/docs.yml`).

## Conventions in short

- Type hints on every public function; `uv run mypy` runs in strict mode.
- Format and lint with ruff (line length 100; rule sets `E`, `F`, `I`, `B`, `UP`, `SIM`, `RUF` and `W605`).
- Every error derives from `NotesMCPError` in `src/notesmcp/core/errors.py`. Reuse an existing subclass before you add one.
- Use `logging.getLogger(__name__)`, never `print`, for runtime output, and never log secrets.
- A bug fix comes with a regression test that fails on the old code.
- Calendar days (today, overdue, due today) come from `LocalDay` in `src/notesmcp/core/clock.py`, never from `datetime.now(UTC)`.
