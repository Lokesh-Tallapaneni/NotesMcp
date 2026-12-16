"""A stand-in ``codex app-server --listen ws://…`` with capability-token auth.

Turn texts pick a behaviour: ``SILENT`` never completes, ``CRASH`` exits, ``ERROR`` fails the
turn, ``SEND:<prefix>`` reports a send_message tool call, ``STREAM`` streams reasoning, a failing
command, a file edit and the answer in pieces, anything else answers ``<n>:<text>``.
A ``test/humanTurn`` request (a second client, like an attached terminal) keeps the thread
active for 1.5 s. ``FAKE_ARGV_FILE`` records the argv, the agent token and every request.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from typing import Any

from websockets.http11 import Response
from websockets.sync.server import ServerConnection, serve

argv = sys.argv[1:]
record = os.environ.get("FAKE_ARGV_FILE")
with open(argv[argv.index("--ws-token-file") + 1], encoding="utf-8") as token_file:
    token = token_file.read().strip()
port = int(argv[argv.index("--listen") + 1].rsplit(":", 1)[1])
clients: list[ServerConnection] = []
state = {"turn": 0}


def note(entry: dict[str, Any]) -> None:
    if record:
        with open(record, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


note({"argv": argv, "token_env": os.environ.get("NOTESMCP_AGENT_TOKEN")})


def send(ws: ServerConnection, message: dict[str, Any]) -> None:
    ws.send(json.dumps(message))


def status(kind: str) -> None:
    for ws in list(clients):
        send(ws, {"method": "thread/status/changed",
                  "params": {"threadId": "codex-thread-1", "status": {"type": kind}}})  # fmt: skip


def human_turn() -> None:
    status("active")
    time.sleep(1.5)
    status("idle")


def turn(ws: ServerConnection, text: str) -> None:
    state["turn"] += 1
    n = state["turn"]
    done = {"method": "turn/completed", "params": {"threadId": "codex-thread-1",
            "turn": {"id": f"t{n}", "status": "completed", "error": None}}}  # fmt: skip
    if text == "SILENT":
        return
    if text == "CRASH":
        os._exit(5)
    if text == "ERROR":
        done["params"]["turn"].update(status="failed", error={"message": "model refused"})
        send(ws, done)
        return
    if text == "LIMIT":
        send(ws, {"method": "account/rateLimits/updated", "params": {"rateLimits": {
            "primary": {"usedPercent": 100, "resetsAt": 1900000000, "windowDurationMins": 300},
            "secondary": {"usedPercent": 40, "resetsAt": 1900500000}}}})  # fmt: skip
        done["params"]["turn"].update(status="failed", error={
            "message": "You've hit your usage limit. Try again later.",
            "codexErrorInfo": "usageLimitExceeded"})  # fmt: skip
        send(ws, done)
        return
    if text.startswith("SEND:"):
        send(ws, {"method": "item/completed", "params": {"item": {
            "type": "mcpToolCall", "server": "notesmcp", "tool": "send_message",
            "arguments": {"to_prefix": text[5:], "body": "hi"}}}})  # fmt: skip
        reply = "sent"
    elif text == "STREAM":
        stream(ws)
        reply = "Hello"
    else:
        send(ws, {"method": "item/completed", "params": {"item": {
            "type": "agentMessage", "text": "working on it", "phase": "commentary"}}})  # fmt: skip
        reply = f"{n}:{text}"
    send(ws, {"method": "item/completed", "params": {"item": {
        "type": "agentMessage", "text": reply, "phase": "final_answer"}}})  # fmt: skip
    send(ws, done)


def item(ws: ServerConnection, method: str, body: dict[str, Any]) -> None:
    send(ws, {"method": method, "params": {"threadId": "codex-thread-1", **body}})


def stream(ws: ServerConnection) -> None:
    item(ws, "item/reasoning/textDelta", {"itemId": "r1", "delta": "Let me look"})
    run = {"type": "commandExecution", "id": "x1", "command": "npm test", "cwd": "."}
    item(ws, "item/started", {"item": {**run, "status": "inProgress"}})
    item(ws, "item/completed", {"item": {**run, "status": "failed",
                                         "aggregatedOutput": "SECRET OUTPUT"}})  # fmt: skip
    edit = {"type": "fileChange", "id": "x2", "changes": [{"path": "src/a.py", "diff": "SECRET"}]}
    item(ws, "item/started", {"item": {**edit, "status": "inProgress"}})
    item(ws, "item/completed", {"item": {**edit, "status": "completed"}})
    for piece in ("Hel", "lo"):
        item(ws, "item/agentMessage/delta", {"itemId": "m1", "delta": piece})


def handler(ws: ServerConnection) -> None:
    clients.append(ws)
    try:
        for raw in ws:
            msg = json.loads(raw)
            note({"request": msg})
            method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
            if method == "initialize":
                send(ws, {"id": mid, "result": {"userAgent": "fake"}})
            elif method == "thread/start":
                send(ws, {"id": mid, "result": {"thread": {"id": "codex-thread-1"}}})
            elif method == "thread/resume":
                if params.get("threadId") == "gone":
                    send(ws, {"id": mid, "error": {"code": -32600, "message": "no rollout"}})
                else:
                    send(ws, {"id": mid, "result": {"thread": {"id": params["threadId"]}}})
            elif method == "turn/start":
                send(ws, {"id": mid, "result": {"turn": {"id": "pending"}}})
                turn(ws, params["input"][0]["text"])
            elif method == "test/humanTurn":
                send(ws, {"id": mid, "result": {}})
                threading.Thread(target=human_turn, daemon=True).start()
    finally:
        clients.remove(ws)


def check(connection: ServerConnection, request: Any) -> Response | None:
    if request.headers.get("Authorization") != f"Bearer {token}":
        return connection.respond(401, "bad token\n")
    return None


with serve(handler, "127.0.0.1", port, process_request=check) as server:
    server.serve_forever()
