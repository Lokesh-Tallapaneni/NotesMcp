"""A stand-in ACP agent (JSON-RPC 2.0 over stdio), like ``hermes acp``.

Prompts pick a behaviour: ``SILENT`` never answers, ``CRASH`` exits, ``ERROR`` answers with a
JSON-RPC error, ``ASK:<kind>:<path>`` asks permission and answers with the option chosen,
``SEND:<prefix>`` reports a send_message tool call, ``STREAM`` reports a read that succeeds and a
command that fails, ``SLOW`` streams words for 30 s unless ``session/cancel`` ends it with
``stopReason: cancelled`` (as Hermes does), ``MODEL`` answers with the model in use (``fake:one``
or ``fake:two``, set by ``session/set_model``), anything else is echoed as ``<n>:<text>`` in two
chunks. ``FAKE_ARGV_FILE`` records every request the client sends.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading

record = os.environ.get("FAKE_ARGV_FILE")
lines: queue.Queue[str] = queue.Queue()


def out(message: dict[str, object]) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    sys.stdout.flush()


def update(session: str, body: dict[str, object]) -> None:
    out({"method": "session/update", "params": {"sessionId": session, "update": body}})


def read_stdin() -> None:
    for line in sys.stdin:
        lines.put(line)
    lines.put("")


def read(timeout: float | None = None) -> dict[str, object]:
    line = lines.get(timeout=timeout)
    if not line:
        sys.exit(0)
    message = json.loads(line)
    if record:
        with open(record, "a", encoding="utf-8") as f:
            f.write(json.dumps(message) + "\n")
    return message


def stream(session: str) -> None:
    update(session, {"sessionUpdate": "tool_call", "toolCallId": "c1", "title": "Read login.js",
                     "kind": "read", "status": "pending", "locations": [{"path": "src/login.js"}],
                     "rawInput": {"path": "src/login.js"}})  # fmt: skip
    output = {"type": "content", "content": {"type": "text", "text": "SECRET FILE"}}
    update(session, {"sessionUpdate": "tool_call_update", "toolCallId": "c1",
                     "status": "completed", "content": [output]})  # fmt: skip
    update(session, {"sessionUpdate": "tool_call", "toolCallId": "c2", "title": "npm test",
                     "kind": "execute", "status": "pending",
                     "rawInput": {"command": "npm test"}})  # fmt: skip
    update(session, {"sessionUpdate": "tool_call_update", "toolCallId": "c2", "status": "failed",
                     "rawOutput": {"output": "SECRET OUTPUT"}})  # fmt: skip


def slow(session: str, mid: object) -> None:
    """Words until ``session/cancel``; anything else waits for after the turn."""
    held: list[dict[str, object]] = []
    for n in range(600):
        update(session, {"sessionUpdate": "agent_message_chunk",
                         "content": {"type": "text", "text": f"word{n} "}})  # fmt: skip
        try:
            message = read(timeout=0.05)
        except queue.Empty:
            continue
        if message.get("method") == "session/cancel":
            out({"id": mid, "result": {"stopReason": "cancelled"}})
            break
        held.append(message)
    else:
        out({"id": mid, "result": {"stopReason": "end_turn"}})
    for message in held:
        lines.put(json.dumps(message) + "\n")


MODELS = [
    {"modelId": "fake:one", "name": "Fake One", "description": "The first"},
    {"modelId": "fake:two", "name": "Fake Two", "description": "The second"},
]


def main() -> None:
    threading.Thread(target=read_stdin, daemon=True).start()
    turn = 0
    model = "fake:one"
    while True:
        msg = read()
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if method == "initialize":
            out({"id": mid, "result": {"protocolVersion": 1,
                 "agentCapabilities": {"loadSession": True}, "authMethods": []}})  # fmt: skip
        elif method == "session/new":
            out({"id": mid, "result": {"sessionId": "acp-session-1", "models": {
                "availableModels": MODELS, "currentModelId": model}}})  # fmt: skip
        elif method == "session/set_model":
            if params.get("modelId") not in [m["modelId"] for m in MODELS]:
                out({"id": mid, "error": {"code": -32602, "message": "unknown model"}})
                continue
            model = str(params["modelId"])
            out({"id": mid, "result": {}})
        elif method == "session/load":
            if params.get("sessionId") == "gone":
                out({"id": mid, "error": {"code": -32002, "message": "no such session"}})
                continue
            old = {"type": "text", "text": "old"}
            update(
                str(params["sessionId"]), {"sessionUpdate": "user_message_chunk", "content": old}
            )
            out({"id": mid, "result": {}})
        elif method == "session/cancel":
            continue
        elif method == "session/prompt":
            session = str(params["sessionId"])
            text = params["prompt"][0]["text"]  # type: ignore[index]
            turn += 1
            if text == "SILENT":
                continue  # never answers, but keeps reading (a cancel arrives next)
            if text == "CRASH":
                sys.exit(4)
            if text == "MODEL":
                update(session, {"sessionUpdate": "agent_message_chunk",
                                 "content": {"type": "text", "text": model}})  # fmt: skip
                out({"id": mid, "result": {"stopReason": "end_turn"}})
                continue
            if text == "ERROR":
                out({"id": mid, "error": {"code": -32603, "message": "provider refused"}})
                continue
            if text.startswith("EDIT:"):
                # Hermes' own shape: the path only in the diff and the tool's input, no locations.
                path = text[5:]
                out({"id": 900 + turn, "method": "session/request_permission", "params": {
                    "sessionId": session,
                    "toolCall": {"toolCallId": "edit-approval-1", "kind": "edit",
                                 "title": f"Approve edit: {path}", "status": "pending",
                                 "content": [{"type": "diff", "path": path, "newText": "x"}],
                                 "rawInput": {"tool": "write_file",
                                              "arguments": {"path": path, "content": "x"}}},
                    "options": [
                        {"optionId": "allow_once", "name": "Allow once", "kind": "allow_once"},
                        {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
                    ]}})  # fmt: skip
                chosen = read()["result"]["outcome"].get("optionId")  # type: ignore[index]
                update(session, {"sessionUpdate": "agent_message_chunk",
                                 "content": {"type": "text", "text": str(chosen)}})  # fmt: skip
                out({"id": mid, "result": {"stopReason": "end_turn"}})
                continue
            if text.startswith("RUN:"):
                out({"id": 900 + turn, "method": "session/request_permission", "params": {
                    "sessionId": session,
                    "toolCall": {"toolCallId": "t1", "title": "terminal", "kind": "execute",
                                 "rawInput": {"command": text[4:]}},
                    "options": [
                        {"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"},
                    ]}})  # fmt: skip
                outcome = read()["result"]["outcome"]  # type: ignore[index]
                said = "ran" if outcome.get("optionId") == "yes" else "refused"
                update(session, {"sessionUpdate": "agent_message_chunk",
                                 "content": {"type": "text", "text": said}})  # fmt: skip
                out({"id": mid, "result": {"stopReason": "end_turn"}})
                continue
            if text.startswith("ASK:"):
                _, kind, path = text.split(":", 2)
                out({"id": 900 + turn, "method": "session/request_permission", "params": {
                    "sessionId": session,
                    "toolCall": {"toolCallId": "t1", "title": f"{kind} {path}", "kind": kind,
                                 "locations": [{"path": path}]},
                    "options": [
                        {"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"},
                    ]}})  # fmt: skip
                answer = read()
                outcome = answer["result"]["outcome"]  # type: ignore[index]
                chosen = outcome.get("optionId", outcome.get("outcome"))
                update(session, {"sessionUpdate": "agent_message_chunk",
                                 "content": {"type": "text", "text": str(chosen)}})  # fmt: skip
                out({"id": mid, "result": {"stopReason": "end_turn"}})
                continue
            if text.startswith("SEND:"):
                update(session, {"sessionUpdate": "tool_call", "toolCallId": "s1",
                                 "title": "mcp_notesmcp_send_message", "kind": "other",
                                 "rawInput": {"to_prefix": text[5:], "body": "hi"}})  # fmt: skip
                update(session, {"sessionUpdate": "agent_message_chunk",
                                 "content": {"type": "text", "text": "sent"}})  # fmt: skip
                out({"id": mid, "result": {"stopReason": "end_turn"}})
                continue
            if text == "SLOW":
                slow(session, mid)
                continue
            if text == "STREAM":
                stream(session)
            update(session, {"sessionUpdate": "agent_thought_chunk",
                             "content": {"type": "text", "text": "thinking"}})  # fmt: skip
            reply = f"{turn}:{text}"
            for part in (reply[:2], reply[2:]):
                update(session, {"sessionUpdate": "agent_message_chunk",
                                 "content": {"type": "text", "text": part}})  # fmt: skip
            out({"id": mid, "result": {"stopReason": "end_turn"}})


if __name__ == "__main__":
    main()
