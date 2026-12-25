# Deploy

This section is for you if you want NotesMCP running on a server (a VPS, a home server or a hosting platform) so that your laptop, your phone and your AI tools all use one copy of your notes. If you only use NotesMCP on the computer it is installed on, you do not need any of this: see [Install](../getting-started/install.md).

## What a deployment looks like

A deployment is one NotesMCP process (`notesmcp --web`) serving everything from one port:

- the web dashboard (including Settings),
- the REST API under `/api/v1`,
- the MCP endpoint at `/mcp` for AI tools,
- the live update stream for browsers and the phone app,
- the probes `/healthz` and `/readyz`, and `/metrics` for Prometheus.

All of it reads and writes one database: a SQLite file by default, or a Postgres 16+ database. Every device and AI tool connects to that one server over HTTP(S) with an API key.

```mermaid
flowchart LR
    phone[Phone app] -->|HTTPS + key| proxy
    browser[Browser] -->|HTTPS + sign-in| proxy
    ai[AI tools over MCP] -->|HTTPS + key| proxy
    proxy[Caddy, nginx or a tunnel] --> app["notesmcp --web<br/>(one process)"]
    app --> db[(SQLite file<br/>or Postgres 16+)]
    app --> sources["GitHub, Todoist,<br/>Notion, ..."]
```

## One process, by design

Run exactly one NotesMCP server per database. Several pieces of state live in the server's memory, and a second process would have its own private copy of each:

- the live update stream that browsers and phones listen to,
- agent wake-ups (an agent waiting for a message is woken by the process that received it),
- the rate-limit counters and the sign-in backoff,
- the per-source sync locks and the scheduled job runner.

`notesmcp --web` always starts a single worker. In practice this means:

- Do not run several replicas or containers on the same data volume or database.
- Do not start the app through another process manager in cluster mode (with PM2, keep `exec_mode: "fork"`).
- On Postgres the server takes a lock on the database, and a second server on the same database is refused at startup. On a host that starts the new instance before stopping the old one, set up the [handover](render-supabase.md#zero-downtime-deploys-on-postgres).
- On SQLite, stdio MCP sessions on the same machine may open the same file beside the server; only one process runs the timed syncs and scheduled jobs.

One server covers a person's or a small team's use. It is single-owner, not multi-tenant.

## Choose a way to deploy

| You want | Use | Page |
|---|---|---|
| A VPS or home server with Docker, HTTPS from your own domain | The Docker image plus Caddy (`deploy/compose.yaml`) | [Docker](docker.md) |
| A hosting platform with no server to manage | Render, with a persistent disk or a Postgres database such as Supabase | [Render and Supabase](render-supabase.md) |
| The desktop app or a plain install, reachable from your phone or the internet | Settings › Network: home network, tunnel or own domain | [Reaching your server](network.md) |
| A server behind your own nginx or Caddy | The proxy examples in `deploy/` | [Reaching your server](network.md#behind-your-own-reverse-proxy) |

The packaged Linux build (the AppImage) can also install itself as a systemd service with `--install-service` and answer its setup questions in the terminal with `--setup`; see [Install](../getting-started/install.md).

## Before you open it to anyone

Work through these pages in order the first time:

1. [Database](database.md): where your data lives, and whether you want SQLite or Postgres.
2. [Reaching your server](network.md): how other devices reach it, and how HTTPS is provided.
3. [Security checklist](security.md): the master key, API keys, sign-in, and what never to expose.
4. [Backups and upgrades](backups-upgrades.md): what to back up, a restore drill, and how upgrades run.

!!! danger "Keep a copy of the master key"
    The master key encrypts the source credentials (GitHub tokens, Notion keys and so on) saved in the database. A backup restored without it can read your notes but not those credentials. Store it somewhere other than the server, such as a password manager. See [The master key](security.md#the-master-key).

## In this section

- [Docker](docker.md): the image, `compose.yaml` with Caddy, probes and Postgres in Docker.
- [Render and Supabase](render-supabase.md): a Render Blueprint with a disk, or Postgres on Supabase, and zero-downtime handover.
- [Reaching your server](network.md): the Settings › Network choices, tunnels, your own domain and reverse proxies.
- [Database](database.md): SQLite or Postgres, and moving between them.
- [Backups and upgrades](backups-upgrades.md): what to back up, restoring, and how upgrades run.
- [Security checklist](security.md): the master key, API keys, sign-in and the escape hatches.
