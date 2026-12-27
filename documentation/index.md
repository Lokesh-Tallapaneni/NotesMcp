# NotesMCP

NotesMCP keeps your tasks and notes from many tools in one place. You use it in a web dashboard and an Android phone app, and AI agents use the same data through the Model Context Protocol (MCP). It runs on your own computer or server, and your data stays in your own database.

## Choose your path

<div class="grid cards" markdown>

-   :material-rocket-launch-outline:{ .lg .middle } **Getting started**

    ---

    Install NotesMCP, sign in for the first time, and connect an AI tool and your phone.

    [Start here](getting-started/index.md)

-   :material-checkbox-marked-outline:{ .lg .middle } **Using NotesMCP**

    ---

    Tasks, notes, projects, planning your day, search, review and records.

    [Read the guide](guide/index.md)

-   :material-source-branch:{ .lg .middle } **Sources**

    ---

    Bring in GitHub, Todoist, Notion, Azure DevOps and file feeds.

    [Connect sources](sources/index.md)

-   :material-robot-outline:{ .lg .middle } **AI clients**

    ---

    Connect Claude Code, Claude Desktop and other MCP clients, and manage API keys.

    [Connect AI clients](ai/index.md)

-   :material-account-multiple-outline:{ .lg .middle } **Agents**

    ---

    Run agents that keep running, chat with them, and decide what they may do.

    [Run agents](agents/index.md)

-   :material-server-outline:{ .lg .middle } **Deploy**

    ---

    Docker, Render with Supabase, network access, the database, backups and security.

    [Deploy it](deploy/index.md)

-   :material-book-open-variant:{ .lg .middle } **Reference**

    ---

    Every setting, command-line flag, MCP tool, REST route and error code.

    [Look it up](reference/index.md)

-   :material-code-braces:{ .lg .middle } **Develop**

    ---

    How the code is laid out, adding a source or agent runtime, hooks and tests.

    [Work on the code](develop/index.md)

</div>

## How it fits together

```mermaid
flowchart LR
    L[Local notes] --> S
    V["Services<br/>GitHub · Todoist · Notion · Azure DevOps"] <--> S
    F["File feeds<br/>Dropbox · Amazon S3 · Google Drive"] --> S
    S[("NotesMCP<br/>your server, one database")]
    S <--> W[Web dashboard]
    S <--> P[Phone app]
    S <--> M[AI clients over MCP]
    S <--> R[Agents NotesMCP runs]
```

Services such as GitHub, Todoist, Notion and Azure DevOps sync both ways: your changes go back to them. File feeds (Dropbox, Amazon S3, Google Drive) are read on each sync and never written to. Local notes live only in NotesMCP.

## What you can do with it

- See every task and note in one list, with Today, Inbox, Upcoming, projects, tags and full-text search.
- Connect Claude Code, Claude Desktop, Cursor or any MCP client, so an agent can find, create and edit your items. An agent's changes are listed in Review, where you keep or revert each one.
- Run long-lived agents (Claude Code, Codex, Hermes, OpenCode) from NotesMCP and chat with them on the web or your phone.
- Use the phone app offline. It syncs with your server when it has a connection.
- Keep it on one computer, share it on your home network, or put it on the internet behind HTTPS.

## Where to go next

If this is your first time, follow [Getting started](getting-started/index.md) from the top. It takes you from an empty folder to a running server with an AI tool connected. Changes between versions are listed in the [release notes](release-notes.md).
