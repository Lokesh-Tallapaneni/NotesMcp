# Claude Code

This page connects Claude Code to NotesMCP, on the computer that runs NotesMCP or from another one. It takes one command.

!!! tip "The quickest way"
    Open Settings › MCP server › **Connect an AI tool**, choose **This computer** or **Another computer**, and press **Claude Code**. NotesMCP shows the exact command for your installation, with the key filled in when one is needed. The steps below explain what that command does and the alternatives.

## Option A: over HTTP (recommended)

Use this when `notesmcp --web` or the desktop app is running. Claude Code then talks to the server's `/mcp`, the same server the web dashboard and the phone app use.

=== "On this computer"

    1. Start NotesMCP (`notesmcp --web`, or open the desktop app).
    2. Add the server:

        ```bash
        claude mcp add --transport http notesmcp http://127.0.0.1:8765/mcp
        ```

        Use your port if you changed `NOTESMCP_WEB_PORT` (default `8765`).

    3. Start a Claude Code session and ask, for example, "What is on my plate today?".

    No key is needed: programs on this computer are trusted to connect. Without a key, the session is a reviewed agent with `write` scope, so its changes are applied and listed in Review for you to keep or revert. To give it a name, another scope or limits, add a key header as in the next tab.

=== "From another computer"

    1. On the computer that runs NotesMCP, open Settings › MCP server › **Connect an AI tool**, choose **Another computer**, and press **Claude Code**.
    2. Optionally tick **Apply its changes without review** (the key then acts as you) or open **Limit to some projects or actions**.
    3. Press **Make a key for Claude Code** and copy the command. It looks like this:

        ```bash
        claude mcp add --transport http notesmcp https://notes.example.com/mcp --header "Authorization: Bearer YOUR_TOKEN"
        ```

    4. Run it on the other computer.

    The key is shown only once. It has `write` scope and the label "Claude Code (connected from Settings)", so you can find it in Settings › API keys.

!!! warning "Use the https address"
    The command uses the address you opened Settings with. If you opened Settings at `http://127.0.0.1:8765` but Claude Code runs elsewhere, change the URL to your public `https://` address before you run it. A key sent over plain `http://` crosses the network readable, and if your proxy answers an `http://` call with a redirect to `https://`, the client may not repeat the request with its key and body, so the call fails. Give the client the `https://` address directly. See [Network access](../deploy/network.md).

### Choose where Claude Code saves the server

`claude mcp add` saves the server for this project only by default. Add `--scope user` to use NotesMCP in every project, or `--scope project` to write it to `.mcp.json` in the project so everyone who clones it gets the entry:

```bash
claude mcp add --scope user --transport http notesmcp http://127.0.0.1:8765/mcp
```

!!! danger "Never commit a key"
    A `--scope project` entry with an `Authorization` header or a `NOTESMCP_API_KEY` in `env` puts your key in `.mcp.json`. Use project scope only for the keyless entry on this computer, or keep the file out of version control.

To write the entry by hand, the HTTP form is:

```json
{
  "mcpServers": {
    "notesmcp": {
      "type": "http",
      "url": "https://notes.example.com/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

Settings › MCP server › **Write the config by hand** shows the same entry for your server.

## Option B: as a stdio server

Use this when you do not run the web server. Claude Code starts `notesmcp` itself for each session.

```bash
claude mcp add --transport stdio notesmcp -- notesmcp
```

Or in `.mcp.json`:

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp" }
  }
}
```

The session acts as a write-scope agent with its own prefix, `stdio-<id>`: its changes are listed in Review and admin tools such as `sync_sources` are refused. To give it a key's identity instead, pass the key in `NOTESMCP_API_KEY`:

```bash
claude mcp add --env NOTESMCP_API_KEY=YOUR_TOKEN --transport stdio notesmcp -- notesmcp
```

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp", "env": { "NOTESMCP_API_KEY": "YOUR_TOKEN" } }
  }
}
```

The session then has that key's prefix, scope, kind and limits, checked on every call. An invalid key stops the server when it starts; a key revoked during the session answers each call with `invalid_api_key`.

!!! note "Settings for a stdio session"
    A stdio server reads `config.toml` in the NotesMCP config folder and the client's `env` block. It also reads a `.env` file, but from the folder Claude Code starts it in, which is usually your project, not NotesMCP's. Put settings for stdio sessions in `config.toml` or `env`.

    If the same computer also runs `notesmcp --web`, only one process runs the timed syncs at a time. Set `NOTESMCP_STDIO_BACKGROUND_SYNC=0` to stop stdio sessions from starting a sync loop at all.

!!! warning "Postgres on Windows"
    A stdio server cannot use a Postgres database on Windows and stops with a message saying so. Run `notesmcp --web` on that database and use Option A, or a stdio entry that runs the bridge (Settings › MCP server › Connect an AI tool › **A stdio-only client**).

## Check the connection

1. Run `claude mcp list`. The `notesmcp` entry should show as connected.
2. In a session, ask Claude to call `get_current_agent`. It answers with the identity, `scope` and `kind` the session uses. A key limited to action groups without Messaging does not have this tool; ask for `get_agent_context` instead.
3. Open the Agents page in NotesMCP. A keyed session appears under **Keys and sessions** with its last activity.

## Hear messages from other agents

Agents connected to the same server message each other with `send_message`. A Claude Code session that should react when a message arrives, even while idle, can use one of these. All three need `notesmcp --web` running.

| Way | What to do |
|---|---|
| WebSocket push | Open a persistent monitor on `ws://127.0.0.1:8765/api/v1/messages/ws` (or your `wss://` address) with `Authorization: Bearer YOUR_TOKEN`. Each frame names a message id; read it with `receive_messages` and acknowledge it with `ack_messages`. The server instructions describe this to Claude Code. |
| `notesmcp agent listen` | Prints one JSON line per message that arrives (`id`, `from`, `from_name`, `preview`). Run it under Claude Code's Monitor tool. `--name NAME` registers the key under that name first. |
| `notesmcp agent channel` | A stdio MCP server for Claude Code's channels: each message arrives in the session as a `<channel>` event and is answered with its `reply` tool, which also marks it read. |

Both commands take `--server URL` (default `http://127.0.0.1:<web_port>`) and `--key KEY` (default `NOTESMCP_API_KEY`; with no key on this computer they read your own inbox, which is refused while agents that NotesMCP runs itself exist, so give them a key then). They exit with status 2 and a sentence when the server refuses the key.

To use the channel, add it to `.mcp.json`:

```json
{
  "mcpServers": {
    "notesmcp-inbox": { "command": "notesmcp", "args": ["agent", "channel"] }
  }
}
```

The channel watches the inbox of the key it runs with, so give it the same key as the session's `notesmcp` entry: set `NOTESMCP_API_KEY` in the shell you start Claude Code from rather than writing the key into `.mcp.json`. A keyless session (`stdio-<id>`, or a keyless HTTP session) has an inbox of its own that the channel cannot watch.

For a NotesMCP server on another computer, add its address to both: `"args": ["agent", "channel", "--server", "https://notes.example.com"]` here, and `--server https://notes.example.com` to the `agent listen` command below. Both keep a WebSocket open to `/api/v1/messages/ws`, so a reverse proxy in front of the server must pass WebSocket upgrades through: Caddy does by default, and nginx needs the `location /api/v1/messages/ws` block in [Reaching your server](../deploy/network.md).

`agent channel` does not register the key, and other agents cannot message a key until it is registered. Register it once: ask the session to call `register_agent`, or run `notesmcp agent listen --key YOUR_TOKEN --name NAME` and stop it after it starts.

Then start Claude Code with:

```bash
claude --dangerously-load-development-channels server:notesmcp-inbox
```

Channels are a research preview in Claude Code, which is why the flag is needed.

## Troubleshooting

| What you see | Why, and what to do |
|---|---|
| `401 missing_api_key` | The call came from another computer without a key, or from this computer while `NOTESMCP_REQUIRE_AUTH` is on. Add the `--header "Authorization: Bearer ..."` part. |
| `401 invalid_api_key` | The key is wrong, revoked or expired. Make a new one (see [API keys](api-keys.md#rotate-a-key)). |
| `401 no_api_keys` | The server is reachable from the network but no key exists yet. Make one in Settings › API keys. |
| `403 insufficient_scope` | The key's scope is too low for that tool, for example `sync_sources` needs `admin`. |
| `403 action_not_allowed` | The key is limited to some action groups and this tool is outside them. |
| `403 browser_request_refused` | A keyless call on this computer used a host name other than `localhost`, `127.0.0.1`, `::1` or one listed in `NOTESMCP_ALLOWED_HOSTS`, or a browser sent it from another site. Use `127.0.0.1`, or send a key. |
| `held_by_rule` | One of your Review rules refused the change. See [Review rules](../guide/review.md#review-rules). |
| A tool is missing | `NOTESMCP_MCP_TOOLSET` is `core` or `search`, or the key is limited. See [Tool sets](index.md#tool-sets). |

The full list of error codes is in the [error reference](../reference/errors.md).
