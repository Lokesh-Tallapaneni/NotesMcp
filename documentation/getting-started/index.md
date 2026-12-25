# Getting started

This section takes you from nothing to a working NotesMCP on your own computer: installed, signed in, with an AI tool connected and, if you want, your phone. Follow the pages in order the first time.

## The steps

1. **[Install](install.md)** NotesMCP from source with `uv`, or use the desktop app.
2. **[First run](first-run.md)**: start the server, choose a sign-in password, decide who can reach NotesMCP, and connect your first source.
3. **[Connect an AI client](connect-ai.md)**: give Claude Code or another MCP client access to your notes.
4. **[The phone app](phone.md)**: connect the phone app with a QR code or your password.

```mermaid
flowchart LR
    I[Install] --> R[Start notesmcp --web]
    R --> P[Choose a password<br/>with the setup link]
    P --> N[Network access]
    N --> A[Connect an AI tool]
    A --> W[Welcome checklist]
    W --> S[Connect a source]
    W --> Ph[Connect a phone]
```

## What you need

| Item | Needed for |
|---|---|
| Python 3.11 or newer | Installing from source |
| [uv](https://docs.astral.sh/uv/) and git | Installing from source |
| A web browser | The web dashboard and the first-run setup |
| An MCP client (for example Claude Code) | Letting an AI agent use your notes |
| An Android phone (Android 8.0 or newer) | The phone app |

You do not need a database server. NotesMCP keeps everything in one SQLite file by default. You can move to Postgres later: see [Database](../deploy/database.md).

## Running it somewhere else

These pages run NotesMCP on the computer you are using, where programs on the same computer are trusted without a key. To run it on a server that is always on, read [Deploy](../deploy/index.md) after you finish here, starting with [Docker](../deploy/docker.md).
