# Connect an AI client

This page gets an AI tool talking to NotesMCP in a few minutes, using Claude Code as the example. Once connected, the tool can find, read, create and edit your tasks and notes through MCP. The [AI clients](../ai/index.md) section covers each client and API keys in depth.

## Two ways to connect

| Way | How it works | Needs |
|---|---|---|
| **HTTP** (recommended) | The tool calls `http://127.0.0.1:8765/mcp` on the running web server. | `notesmcp --web` (or the desktop app) running. |
| **stdio** | The tool starts `notesmcp` itself and talks to it over stdin and stdout. | The `notesmcp` command installed on the same computer. |

HTTP shares one running server between your browser, your phone and every AI tool, and it works from other computers with a key. Use stdio when you do not want a server running.

## The quickest path: Claude Code on this computer

1. Make sure NotesMCP is running (`notesmcp --web`).
2. In the web dashboard, open **Settings › MCP server**.
3. Under **Connect an AI tool**, leave **This computer** selected and select **Claude Code**.
4. Select **Copy** and run the command in a terminal:

    ```bash
    claude mcp add --transport http notesmcp http://127.0.0.1:8765/mcp
    ```

5. Start Claude Code and ask it about your notes, for example "What is due today in NotesMCP?". `claude mcp list` shows whether the server is connected.

No key is needed: programs on the computer that runs NotesMCP are trusted. A tool connected this way acts as an **agent**: its changes are applied and listed in **Review**, where you **Keep** or **Revert** each one. See [Reviewing agent changes](../guide/review.md).

!!! note "A different port"
    If you changed `NOTESMCP_WEB_PORT`, or the desktop app picked another free port, the copied text already has the right address. Always copy it from Settings rather than typing it.

## Connect from another computer

A tool on another computer needs a key, and NotesMCP must be reachable from that computer (see **Settings › Network** and [Reaching your server](../deploy/network.md)).

1. In **Settings › MCP server › Connect an AI tool**, select **Another computer**.
2. Optional choices:
    - **Apply its changes without review** makes a key that acts as you, so its changes skip Review.
    - **Limit to some projects or actions** restricts a reviewed key to the projects and action groups you tick. A key that acts as you cannot be limited.
3. Select the tool, then **Make a key for** the tool.
4. Copy the text. For Claude Code it carries the key in a header:

    ```bash
    claude mcp add --transport http notesmcp https://notes.example.com/mcp --header "Authorization: Bearer YOUR_TOKEN"
    ```

The key is shown only once. It is listed in **Settings › API keys** as "Claude Code (connected from Settings)", where you can revoke it and, for a reviewed key, change its limits. If the tool already has a key, Settings shows **Key in use** and offers **Replace the key** instead of making a second one.

!!! warning "Use HTTPS beyond your home network"
    A key sent over plain `http://` can be read by anyone on the network path. Use HTTPS for anything beyond your own home network.

## Connect over stdio

Add NotesMCP to the client's MCP configuration, for example a project's `.mcp.json` for Claude Code:

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp" }
  }
}
```

The client starts `notesmcp` when it needs it. Without a key, a stdio session is a write-scope agent with its own name (`stdio-` followed by an id): its edits go through Review, and tools that need admin scope are refused. To give the session a specific identity, pass a key in the client's `env` block:

```json
{
  "mcpServers": {
    "notesmcp": {
      "command": "notesmcp",
      "env": { "NOTESMCP_API_KEY": "YOUR_TOKEN" }
    }
  }
}
```

The session then has that key's scope and kind. A person key is not reviewed. An invalid key stops the server at start, and a key revoked during the session is refused on the next call. With `NOTESMCP_REQUIRE_AUTH` on, a stdio session without a key is refused.

!!! note
    A stdio server reads settings from `config.toml` and the client's `env` block. It reads a `.env` file only from the folder the client starts it in, so do not rely on `.env` for stdio sessions. On Windows, stdio cannot open a Postgres database; use HTTP there.

## Other clients

**Connect an AI tool** has ready-made text for each of these. Pick the tool and copy what it shows.

| Tool | Where the text goes |
|---|---|
| **Claude Code** | A `claude mcp add` command to run in a terminal. |
| **Claude Desktop** | `claude_desktop_config.json` (Settings, Developer, Edit Config), then restart. It runs `npx mcp-remote`, so it needs Node.js. |
| **Cursor** | `.cursor/mcp.json` (or Settings, MCP), then reload. |
| **A stdio-only client** | The client's MCP servers. It runs NotesMCP's bridge (`--mcp-bridge`), which starts NotesMCP when needed. |
| **Another MCP client** | The URL and headers, for any client that supports HTTP MCP. |

To write the configuration yourself, open **Write the config by hand** at the bottom of **Settings › MCP server** and switch between **HTTP** and **Local (stdio)**. Details per client: [Claude Code](../ai/claude-code.md), [Claude Desktop](../ai/claude-desktop.md), [Other MCP clients](../ai/other-clients.md).

## Make a key from the command line

On a server without a browser at hand, make a key with the CLI. It prints the key once:

```bash
notesmcp --mint-key "Claude Code" --kind agent --scope write
```

`--kind agent` (the default) lists the key's changes in Review; `--kind person` applies them directly. `--scope` is `read`, `write` (the default) or `admin`, and `--expires-days N` makes the key expire. See [API keys and scopes](../ai/api-keys.md).

## Which tools the agent sees

By default an agent sees every tool. **Settings › MCP server › Tools agents can see** shows the current set; to change it, set `NOTESMCP_MCP_TOOLSET` to `full`, `core` (read, search, create and edit) or `search` (agents look tools up when they need them) and restart. Every tool is listed in [MCP tools](../reference/mcp-tools.md).

## Next step

Put NotesMCP on your phone: [The phone app](phone.md).
