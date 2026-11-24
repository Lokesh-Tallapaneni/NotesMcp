"""Ready-to-copy setup text for connecting an AI tool to this server (one tested source)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Client:
    id: str
    title: str
    where: str  # where the person pastes the text
    format: str  # "shell" or "json"


CLIENTS: tuple[Client, ...] = (
    Client("claude-code", "Claude Code", "Run this in a terminal.", "shell"),
    Client(
        "claude-desktop",
        "Claude Desktop",
        "Add it to claude_desktop_config.json (Settings, Developer, Edit Config), then restart. "
        "Needs Node.js for npx.",
        "json",
    ),
    Client(
        "cursor", "Cursor", "Add it to .cursor/mcp.json (or Settings, MCP), then reload.", "json"
    ),
    Client(
        "other",
        "Another MCP client",
        "Use these values in any client that supports HTTP MCP.",
        "json",
    ),
)

_BY_ID = {c.id: c for c in CLIENTS}


def client_for(client_id: str) -> Client | None:
    return _BY_ID.get(client_id)


def label_for(client: Client) -> str:
    """The label the created key gets, so Settings -> API keys shows which tool it belongs to."""
    return f"{client.title} (connected from Settings)"


def snippet(client: Client, base_url: str, token: str) -> str:
    """The text to paste, with the key filled in."""
    url = base_url.rstrip("/") + "/mcp"
    header = f"Authorization: Bearer {token}"
    if client.id == "claude-code":
        return f'claude mcp add --transport http notesmcp {url} --header "{header}"'
    if client.id == "claude-desktop":
        config: dict[str, Any] = {
            "mcpServers": {
                "notesmcp": {
                    "command": "npx",
                    "args": ["-y", "mcp-remote", url, "--header", header],
                }
            }
        }
    else:
        config = {
            "mcpServers": {
                "notesmcp": {"url": url, "headers": {"Authorization": f"Bearer {token}"}}
            }
        }
    return json.dumps(config, indent=2)
