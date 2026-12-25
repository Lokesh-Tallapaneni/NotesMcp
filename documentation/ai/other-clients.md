# Other MCP clients

This page is for connecting any MCP client other than Claude Code and Claude Desktop: Cursor, other editors and agent frameworks, or your own program. It lists the values every client needs and what to do when a client only speaks stdio.

!!! tip "The quickest way"
    Settings › MCP server › **Connect an AI tool** has ready entries for **Cursor**, **A stdio-only client** and **Another MCP client**. Choose **This computer** or **Another computer**, press the client, and copy what it shows.

## The values for an HTTP client

Any client that supports MCP over HTTP (Streamable HTTP) needs two things:

| Value | On this computer | From another computer |
|---|---|---|
| URL | `http://127.0.0.1:8765/mcp` | `https://notes.example.com/mcp` |
| Header | none | `Authorization: Bearer YOUR_TOKEN` |

`notesmcp --web` or the desktop app must be running. The port is `NOTESMCP_WEB_PORT` (default `8765`).

Clients that read an `mcpServers` file take an entry like this, which is what **Another MCP client** shows:

```json
{
  "mcpServers": {
    "notesmcp": {
      "url": "https://notes.example.com/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

Some clients want the transport named. Settings › MCP server › **Write the config by hand** (HTTP) shows that form:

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

### The key header

The server reads the key from either header:

| Header | Value |
|---|---|
| `Authorization` | `Bearer nmcp_<prefix>.<secret>` |
| `X-NotesMCP-API-Key` | `nmcp_<prefix>.<secret>` |

Use `X-NotesMCP-API-Key` for a client or proxy that strips `Authorization`. If both are sent, `Authorization` wins.

Make the key in Settings › API keys (see [API keys and scopes](api-keys.md)), or let **Connect an AI tool** make one for the client: choose **Another computer**, press the client, then **Make a key for ...**. Always use the `https://` address from another computer; see [Claude Desktop › https, not http](claude-desktop.md#https-not-http-for-another-computer).

### Sessions

The server keeps an MCP session per client and returns its id in the `Mcp-Session-Id` header; MCP client libraries send it back on every call. A keyless client on this computer is identified by that session, so each session counts as its own reviewed agent. A client with a key is the key, whatever the session.

## Cursor

1. Open `.cursor/mcp.json` in your project (or Cursor's Settings › MCP).
2. Add the entry from Settings › MCP server › Connect an AI tool › **Cursor**. On this computer it is:

    ```json
    {
      "mcpServers": {
        "notesmcp": { "url": "http://127.0.0.1:8765/mcp" }
      }
    }
    ```

    From another computer, the entry also has `"headers": { "Authorization": "Bearer YOUR_TOKEN" }` and your `https://` address.

3. Reload Cursor.

## Clients that only speak stdio

A client that can only start a local program has two choices.

=== "Bridge to the running server"

    Use **A stdio-only client** in Connect an AI tool. Its entry runs NotesMCP's `--mcp-bridge`, which relays stdio to the running server's `/mcp`, starts NotesMCP if it is not running (waiting up to 20 seconds), and never opens the database itself. For another computer it adds `--url` and the key in `NOTESMCP_BRIDGE_KEY`. Details in [Claude Desktop › Use the bridge](claude-desktop.md#option-c-use-the-bridge).

    ```json
    {
      "mcpServers": {
        "notesmcp": {
          "command": "C:\\path\\to\\NotesMCP\\notesmcp-cli.exe",
          "args": ["--mcp-bridge", "--url", "https://notes.example.com"],
          "env": { "NOTESMCP_BRIDGE_KEY": "YOUR_TOKEN" }
        }
      }
    }
    ```

=== "Run notesmcp directly"

    The client starts its own NotesMCP stdio server on this computer's database. Pass a key in `NOTESMCP_API_KEY` to give the session that key's identity; without one it is a reviewed write-scope agent (`stdio-<id>`).

    ```json
    {
      "mcpServers": {
        "notesmcp": { "command": "notesmcp", "env": { "NOTESMCP_API_KEY": "YOUR_TOKEN" } }
      }
    }
    ```

    This does not work with a Postgres database on Windows. A stdio server reads settings from `config.toml` and its `env` block, not from NotesMCP's `.env`.

## Keep the tool list small

Every tool schema is loaded into each session. For a client with a small context, or many sessions, set `NOTESMCP_MCP_TOOLSET=core` (18 everyday tools) or `search` (three discovery tools that look the rest up) on the server and restart. A key limited to some action groups also sees only those tools. See [Tool sets](index.md#tool-sets).

## Check the connection

1. Call `tools/list`. You should see `find_items`, `create_item` and the other tools of the published set. With `NOTESMCP_MCP_TOOLSET=search` you see only `search_tools`, `describe_tools` and `run_tools`; make the next two calls through `run_tools`.
2. Call `get_current_agent`. It answers with the identity, `scope` and `kind` the client uses. A key limited to action groups without Messaging does not have this tool; skip to the next step.
3. Call `get_agent_context`. It returns what is overdue, due and planned today, assigned and in the inbox, and, for a limited key, what it can reach.

If a call is refused, the error has a `code`, a `message` and `details`; the common codes are in [Claude Code › Troubleshooting](claude-code.md#troubleshooting) and all of them in the [error reference](../reference/errors.md).
