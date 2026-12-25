# Claude Desktop

This page connects Claude Desktop to NotesMCP. Claude Desktop starts its MCP servers as local programs (stdio), so there are three ways in: run `notesmcp` directly, relay to a running server with `mcp-remote`, or relay with NotesMCP's own bridge.

!!! tip "The quickest way"
    Open Settings › MCP server › **Connect an AI tool**, choose **This computer** or **Another computer**, and press **Claude Desktop** (an `mcp-remote` entry) or **A stdio-only client** (a bridge entry). NotesMCP shows the entry for your installation, with the key filled in when one is needed.

## Where the config file is

All three options are an entry under `mcpServers` in `claude_desktop_config.json`. Open it from Claude Desktop with Settings › Developer › **Edit Config**, or find it here:

=== "Windows"

    `%APPDATA%\Claude\claude_desktop_config.json`

=== "macOS"

    `~/Library/Application Support/Claude/claude_desktop_config.json`

After every change, quit Claude Desktop completely and start it again; it reads the file only at start.

## Option A: run `notesmcp` directly

Use this on the computer where NotesMCP is installed, when you do not run the web server. Claude Desktop starts a NotesMCP stdio server for its session.

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp" }
  }
}
```

If Claude Desktop cannot find the command, give its full path, as printed by `where notesmcp` on Windows or `which notesmcp` on macOS. In JSON, double every backslash of a Windows path:

```json
{
  "mcpServers": {
    "notesmcp": { "command": "C:\\path\\to\\notesmcp.exe" }
  }
}
```

Without a key the session is a write-scope agent with its own prefix, `stdio-<id>`: its changes are listed in Review and admin tools such as `sync_sources` are refused. To give it a key's identity, scope and limits, pass the key:

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp", "env": { "NOTESMCP_API_KEY": "YOUR_TOKEN" } }
  }
}
```

An invalid key stops the server at start; a key revoked during the session answers each call with `invalid_api_key`.

!!! note "Settings for a stdio session"
    The server reads `config.toml` from the NotesMCP config folder and the `env` block above. A `.env` file is read from the folder Claude Desktop starts it in, which is not NotesMCP's, so put any setting a stdio session needs in `config.toml` or `env`.

!!! warning "Not with Postgres on Windows"
    A stdio server cannot use a Postgres database on Windows. Run `notesmcp --web` on that database and use Option B or C.

## Option B: relay with `mcp-remote`

Use this when `notesmcp --web` or the desktop app is running, on this computer or another. `mcp-remote` is a small Node.js program that turns Claude Desktop's stdio into HTTP calls to the server's `/mcp`. It needs [Node.js](https://nodejs.org) installed, for `npx`.

=== "On this computer"

    ```json
    {
      "mcpServers": {
        "notesmcp": {
          "command": "npx",
          "args": ["-y", "mcp-remote", "http://127.0.0.1:8765/mcp"]
        }
      }
    }
    ```

    No key is needed on this computer; the session is a reviewed write-scope agent. Use your port if you changed `NOTESMCP_WEB_PORT`.

=== "From another computer"

    1. On the computer that runs NotesMCP, open Settings › MCP server › **Connect an AI tool**, choose **Another computer**, and press **Claude Desktop**.
    2. Optionally tick **Apply its changes without review** or open **Limit to some projects or actions**.
    3. Press **Make a key for Claude Desktop** and copy the entry. It looks like this:

        ```json
        {
          "mcpServers": {
            "notesmcp": {
              "command": "npx",
              "args": [
                "-y",
                "mcp-remote",
                "https://notes.example.com/mcp",
                "--header",
                "Authorization: Bearer YOUR_TOKEN"
              ]
            }
          }
        }
        ```

    4. Paste it into `claude_desktop_config.json` on the other computer and restart Claude Desktop.

    The key is shown once, has `write` scope, and is labelled "Claude Desktop (connected from Settings)" in Settings › API keys.

## Option C: use the bridge

The desktop app (`NotesMCP.exe` on Windows, the AppImage on Linux) includes `--mcp-bridge`, a stdio program that relays every MCP message to a running NotesMCP's `/mcp`. It needs no Node.js, and it never opens your database itself, so there is never a second process writing to it.

1. Open Settings › MCP server › **Connect an AI tool**, choose **This computer** or **Another computer**, and press **A stdio-only client**.
2. Copy the entry. It names the bridge program of your installation: on Windows `notesmcp-cli.exe` beside `NotesMCP.exe` (the window program has no stdio of its own), on Linux the AppImage.
3. Paste it into `claude_desktop_config.json` and restart Claude Desktop.

On this computer the entry looks like this (with your install path):

```json
{
  "mcpServers": {
    "notesmcp": {
      "command": "C:\\path\\to\\NotesMCP\\notesmcp-cli.exe",
      "args": ["--mcp-bridge"]
    }
  }
}
```

If NotesMCP is not running, the bridge starts it (the desktop app in the background, or the systemd service if one is installed) and waits up to 20 seconds for it to answer. Its changes are listed in Review, like those of any keyless tool on this computer.

For a NotesMCP on another computer, the bridge also takes the address and a key. NotesMCP must be installed on the computer that runs the bridge too.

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

| Option | Meaning |
|---|---|
| `--mcp-bridge` | Relay MCP on stdin and stdout to the running NotesMCP. |
| `--url URL` | Another computer's NotesMCP address. Needs a key. |
| `--key KEY` | The API key for `--url`. Prefer `NOTESMCP_BRIDGE_KEY` in `env`, which keeps the key out of process listings. |
| `--insecure` | Allow a plain `http://` address for another computer. Only on a network that is yours alone. |

!!! note "Paths in the examples"
    `C:\path\to\NotesMCP\` stands for your install folder. Copy the entry from Settings, which fills in the real path. On a computer without the desktop app (NotesMCP installed from source), Settings gives a Python command that runs the same bridge.

## https, not http, for another computer

When Claude Desktop runs on another computer, give it the server's `https://` address.

- The bridge refuses a plain `http://` address other than this computer when a key is set, because the key would cross the network readable. `--insecure` overrides this; use it only on a network that is yours alone.
- The setup text in Settings uses the address you opened Settings with. If you opened it at `http://127.0.0.1:8765`, replace that part with your public `https://` address before you paste it on the other computer.
- Do not rely on a redirect from `http://` to `https://`. If your proxy answers an `http://` call with a redirect, the client may not repeat the request with its key and body, and the call fails. Give the `https://` address directly.

Setting up HTTPS (a tunnel, your own domain, or a reverse proxy) is covered in [Network access](../deploy/network.md).

## Check the connection

1. Restart Claude Desktop and open Settings › Developer, which lists `notesmcp` and whether it started.
2. In a chat, ask Claude to call `get_current_agent`. It answers with the identity, `scope` and `kind` the session uses. A key limited to action groups without Messaging does not have this tool; ask for `get_agent_context` instead.
3. With a key, the Agents page in NotesMCP lists it under **Keys and sessions** with its last activity.

If a call is refused, the error code says why; see [Claude Code › Troubleshooting](claude-code.md#troubleshooting) for the common ones and the [error reference](../reference/errors.md) for all of them.
