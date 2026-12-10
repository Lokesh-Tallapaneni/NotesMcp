"""Ready-to-copy setup text for connecting an AI tool to this server (one tested source)."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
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
        "stdio",
        "A stdio-only client",
        "Add it to the client's MCP servers. It runs NotesMCP's bridge, which starts NotesMCP when "
        "needed; on another computer, NotesMCP must be installed there too.",
        "json",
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


def snippet(client: Client, base_url: str, token: str | None) -> str:
    """The text to paste, with the key filled in; no key for a tool on this computer."""
    url = base_url.rstrip("/") + "/mcp"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if client.id == "claude-code":
        flags = "".join(f' --header "{name}: {value}"' for name, value in headers.items())
        return f"claude mcp add --transport http notesmcp {url}{flags}"
    if client.id == "stdio":
        command, *args = bridge_command()
        bridge: dict[str, Any] = {"command": command, "args": args}
        if token:
            bridge["args"] += ["--url", base_url.rstrip("/")]
            bridge["env"] = {"NOTESMCP_BRIDGE_KEY": token}
        return json.dumps({"mcpServers": {"notesmcp": bridge}}, indent=2)
    if client.id == "claude-desktop":
        args = ["-y", "mcp-remote", url]
        for name, value in headers.items():
            args += ["--header", f"{name}: {value}"]
        config: dict[str, Any] = {"mcpServers": {"notesmcp": {"command": "npx", "args": args}}}
    else:
        server: dict[str, Any] = {"url": url}
        if headers:
            server["headers"] = headers
        config = {"mcpServers": {"notesmcp": server}}
    return json.dumps(config, indent=2)


def bridge_command() -> list[str]:
    """How a stdio client starts this installation's ``--mcp-bridge``."""
    if getattr(sys, "frozen", False):
        if sys.platform == "win32":  # the console twin: the window program has no stdio
            program = str(Path(sys.executable).with_name("notesmcp-cli.exe"))
        else:  # an update replaces the AppImage in place, so its path stays valid
            program = os.environ.get("APPIMAGE") or sys.executable
        return [program, "--mcp-bridge"]
    return [sys.executable, "-m", "notesmcp.desktop.app_main", "--mcp-bridge"]


def local_base_url(port: int) -> str:
    """Where a tool on this computer reaches the server; callers here need no key."""
    return f"http://127.0.0.1:{port}"
