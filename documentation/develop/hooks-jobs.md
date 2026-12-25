# Hooks and scheduled jobs

This page shows how to run your own code when something happens in NotesMCP (a sync finishes, a source is connected or disconnected, a body is written) or on a timer. It is for contributors adding behaviour that should follow an event without slowing it down or making it fail.

Hooks and jobs live in `src/notesmcp/hooks/`, one file each. A file declares a `HookSpec` or a `JobSpec` with a decorator, and `hooks/discovery.py` finds it by scanning the package. There is no list to edit.

```mermaid
flowchart LR
    SYNC[A sync finishes] -->|SyncFinished| RUN[Hook runner]
    CONN[Credentials saved or removed<br/>in Settings] -->|SourceChanged| RUN
    BODY[A write sets a body] -->|BodyChanged, inline| RUN
    TICK[Background tick] --> JOBS[Scheduled jobs]
    RUN -->|HookContext| H[Your hook]
    JOBS -->|JobContext| J[Your job]
```

## Hooks

### The three kinds of event

| Decorator | Event | When it runs |
|---|---|---|
| `@on_sync(...)` | `sync.finished` (`SyncFinished`) | In the background after a sync run ends. By default only when the outcome is `ok`. |
| `@on_source(connected=True, ...)` | `source.connected` (`SourceChanged`) | In the background after a source's credentials are saved. `connected=False` gives `source.disconnected`, after they are removed. |
| `@on_body_changed(...)` | `item.body_changed` (`BodyChanged`) | Inline, inside a write through this server that set an item's body, before the write returns. |

The event objects carry:

- `SyncFinished`: `source`, `outcome` (`ok`, `partial`, `failed`, `skipped_ratelimit` or `not_configured`), `changes` and `finished_at`. `changes` is a `SyncChanges` with the item ids `created`, `updated`, `completed`, `reopened`, `deleted` and `assigned` (newly assigned to you), `diffs` (each update as `{field: (old, new)}`), and `touched` (every id created, updated or deleted, once).
- `SourceChanged`: `source`, `connected` and `at`.
- `BodyChanged`: `item_id`, `source`, `op`, `body` and `at`.

### Decorator options

| Option | Default | Meaning |
|---|---|---|
| `name` | required | The hook's name, unique across hooks and jobs. It is the name you switch it off by and the label in `/metrics`. |
| `sources` | `"*"` | A `frozenset` of source names to run for, or `"*"` for every source. |
| `when` | outcome is `ok` | `on_sync` only: a predicate on the event. A `when` that raises counts as a failure and the hook is skipped. |
| `timeout_secs` | `10.0` | The hook is cancelled after this long. |
| `order` | `100` | Hooks for one event run one after another, lower `order` first. |
| `default_enabled` | `False` | Whether the hook runs without a `[hooks]` entry. Set it to `True` for a hook that ships in `hooks/`. |

!!! note "Built-in hooks and jobs are on by default"
    `tests/hooks/test_sync_hooks.py` and `tests/hooks/test_scheduled_jobs.py` check that every hook and job found in `hooks/` declares `default_enabled=True`. A hook that should be optional still ships on, and people switch it off by name.

### What a hook may use: HookContext

A hook never gets the cache. The aggregator builds a `HookContext` for it with these members:

| Member | What it does |
|---|---|
| `name` | The hook's own name. |
| `logger` | A logger adapter for the hook. |
| `publish(event)` | Sends a live-update event to open pages and phones. Events the hooks of one sync publish reach pages as one update. |
| `get_items(ids)` | Item rows by id, read only; unknown ids are skipped. |
| `refresh_wikilinks(item_id, body)` | Records the `[[wikilinks]]` in an item's body. |
| `source_title(name)` | A source's display name, such as `Todoist`. |
| `sync_soon(name)` | Asks the background loop to sync a source on a tick that starts now, stale or not. Returns `False` when no background sync runs (tests, `--doctor`) or the source is not configured. |

`tests/test_layer_imports.py` stops a hook from importing the services, web, adapters, aggregator, sources, cache or credentials packages. If a hook needs something more, add a member to `HookContext` in `hooks/contract.py` and build it in `AggregatorService` (`aggregator/service.py`), rather than reaching around the context.

### Example: a sync hook

This hook logs how many items a sync completed. It runs after `ok` and `partial` runs that completed anything:

```python title="src/notesmcp/hooks/log_completions.py"
"""Log how many items each sync completed."""

from __future__ import annotations

from notesmcp.hooks.contract import HookContext, SyncFinished, on_sync


@on_sync(
    name="log_completions",
    when=lambda e: e.outcome in {"ok", "partial"} and bool(e.changes.completed),
    order=60,
    default_enabled=True,
)
async def log_completions(event: SyncFinished, ctx: HookContext) -> None:
    ctx.logger.info(
        "sync_completed_items",
        extra={"source": event.source, "items": len(event.changes.completed)},
    )
```

The built-in hooks are good templates:

| Hook | Event | What it does |
|---|---|---|
| `assigned_delta` | `sync.finished` (`ok`, something newly assigned) | Tells open pages and phones which items a sync assigned to you. |
| `wikilinks` | `sync.finished` (`ok` or `partial`, bodies created or changed) | Records the `[[wikilinks]]` of synced bodies. |
| `ui_refresh` | `sync.finished` (`ok` or `partial`, anything changed) | Refreshes open pages and phones once. |
| `sync_on_connect` | `source.connected` | Syncs a newly connected source at once instead of at the next interval. |
| `wikilinks_on_write` | `item.body_changed` | Stores an edited body's links before the write returns. |

### How hooks fail

A hook never fails or delays the thing that caused it.

- Sync and source hooks start in the background and the sync returns at once. A hook that raises or runs past `timeout_secs` is logged with its name and the next hook still runs.
- Body hooks run inline, so they delay the write by their own run time; keep them quick. A failure or timeout is logged and never fails the write, which is already stored.
- Every failure or timeout is counted by name and reported on `/metrics` as `notesmcp_hook_failures{hook="<name>"}` (times since the server started).

The sync itself does not depend on hooks: the source's store writes each change into the change log in the same transaction as the item, so History is complete even with every hook switched off.

## Scheduled jobs

A job runs from the background loop once its interval has passed since its last run.

```python title="src/notesmcp/hooks/purge_archived.py"
"""Delete archived items whose time in the archive is up."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="purge_archived", minutes=10, default_enabled=True)
async def purge_archived(ctx: JobContext) -> None:
    purged = await ctx.maintenance.purge_archived(ctx.now)
    if purged:
        ctx.logger.info("archive_purged", extra={"items": purged})
```

`@every` takes `name`, `minutes` and `hours` (together they must be a positive interval, or it raises `ValueError`), `timeout_secs` (default `60.0`) and `default_enabled` (default `False`; built-in jobs set `True`).

### What a job may use: JobContext

| Member | What it does |
|---|---|
| `name`, `logger` | The job's name and logger. |
| `now` | The time of this tick. |
| `maintenance` | Housekeeping that keeps this server's retention settings: `purge_archived`, `prune_change_log`, `purge_idempotency_keys`, `prune_record_failures`, `prune_webhook_attempts`, `prune_automation_runs`, `prune_agent_messages`, `refresh_planner_stats`. |
| `deliver_webhooks(now)` | Queues each outbound webhook's new events and sends the due ones. |
| `deliver_automations(now)` | The same for automations. |
| `check_updates(now)` | Checks for an app update (packaged builds only). |

As with hooks, a job that needs more gets a new member on `JobContext` or `Maintenance`, built in `aggregator/service.py`.

### How jobs run

- Only one process per database runs scheduled jobs: the one that holds the background-work claim (see [Architecture](architecture.md#process-model)).
- Due jobs run side by side, so a slow one never holds up the others. A job still running from an earlier tick is not started again.
- Each job's last run is kept in `app_settings` as `job_last_run:<name>`, so a restart does not run it again early.
- A failed run still counts as a run, so a broken job is not retried on every tick. Failures and timeouts are logged and counted as `notesmcp_job_failures{job="<name>"}` on `/metrics`.

The built-in jobs:

| Job | Every | What it does |
|---|---|---|
| `deliver_webhooks` | 1 minute (and early, after a change) | Sends outbound webhooks and prunes their delivery log. |
| `deliver_automations` | 1 minute (and early, after a change) | Queues what each enabled automation matched, sends the due runs and prunes old runs. |
| `purge_archived` | 10 minutes | Deletes archived items whose time in the archive is up. |
| `check_updates` | 15 minutes | Looks for an app update; the check itself is daily, and nothing happens when running from source. |
| `prune_change_log` | 1 hour | Removes old change-log entries. |
| `purge_idempotency_keys` | 1 hour | Removes idempotency keys past their lifetime. |
| `prune_record_failures` | 1 hour | Removes old rejected record writes. |
| `prune_agent_messages` | 1 hour | Removes old agent messages. |
| `refresh_planner_stats` | 6 hours | Refreshes SQLite's query-planner statistics; does nothing on Postgres. |

## Switching hooks and jobs off

Hooks and jobs share one switch, by name.

=== "config.toml"

    ```toml
    [hooks]
    ui_refresh = false
    deliver_webhooks = false
    ```

    A `true` value turns on a hook or job whose `default_enabled` is `False`.

=== "Environment"

    ```bash
    NOTESMCP_HOOKS_DISABLED=ui_refresh,deliver_webhooks
    ```

    A comma-separated list of names. It wins over `[hooks]`.

The switch is read when the server starts. See [Settings](../reference/settings.md) for where `config.toml` lives.

## Testing a hook or job

Put tests in `tests/hooks/`. The existing tests show both styles: drive a `HookRunner` directly with hand-made events and a stub `HookContext`, or run a real sync against a real `UnifiedCache` and check what the hook did. For jobs, `tests/hooks/test_scheduled_jobs.py` builds `ScheduledJobs` over a real cache and calls `run_due` with chosen times, so intervals and restarts are tested without waiting. Discovery itself is covered: two hooks with one name, or a file in `hooks/` that declares neither a `HookSpec` nor a `JobSpec`, stop startup with a `ConfigError`.
