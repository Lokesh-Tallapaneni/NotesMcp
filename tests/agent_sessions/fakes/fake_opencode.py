"""A stand-in for ``opencode serve --stdio``: the HTTP routes and events the runtime uses.

Shapes follow OpenCode 2.4.5's own OpenAPI document. Sessions live in the SQLite file that
``OPENCODE_DB`` names, so a restart resumes them and a copied file carries them. Whether a tool
asks is decided from ``OPENCODE_CONFIG_CONTENT`` as OpenCode does it: only the
``experimental.tool.auto`` policy makes every call ask.

Prompts pick a behaviour: ``SILENT`` never ends the turn, ``CRASH`` exits, ``ERROR`` fails it,
``BURST`` streams 60 pieces at once, ``KEYS`` answers with the provider settings it was given,
``FAIL:<json>`` fails it with that error, ``RETRY:<json>`` schedules a retry and goes quiet,
``SEND:<prefix>`` calls send_message, ``STREAM`` streams thinking, text and two steps, ``SLOW``
streams until an interrupt, ``MODEL`` answers with the model in use, ``RUN:<command>`` asks before
a command, ``ASK:<json>`` asks exactly that and answers with the decision, ``PAIR`` asks for two
calls of one message (refusing one settles both), ``FORM`` puts a form and answers once it is
gone, ``LOSE`` cuts the event stream, ``LATE`` answers and then starts a run of its own that asks
(what a background command that ends does), ``LATE?`` answers with how that ask went, anything
else answers ``<n>:<text>``.

A tool the settings do not list is refused without a question.

``FAKE_ARGV_FILE`` records the argv, environment and every request; ``FAKE_LOOSE`` runs commands
without asking; ``FAKE_FOREIGN`` names one more settings file; ``FAKE_OTHER_MCP`` one more server;
``FAKE_NO_EVENTS`` and ``FAKE_NO_LOOKUP`` make the event stream or a session lookup fail.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

argv = sys.argv[1:]
record = os.environ.get("FAKE_ARGV_FILE")
config = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
# The real server drops it from its environment in ``--stdio`` mode.
password = os.environ.pop("OPENCODE_PASSWORD")
lock = threading.RLock()
streams: list[queue.Queue[dict[str, Any] | None]] = []
pending: dict[str, dict[str, Any]] = {}
answers: dict[str, dict[str, Any]] = {}
stops: dict[str, threading.Event] = {}
running: set[str] = set()
forms: set[str] = set()
mcp: dict[str, Any] = {}
state = {"n": 0, "late": ""}
MODELS = [
    {"id": n, "providerID": "fake", "name": n.title(), "enabled": True} for n in ("one", "two")
]


def note(entry: dict[str, Any]) -> None:
    if record:
        with lock, open(record, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def database() -> sqlite3.Connection:
    db = sqlite3.connect(os.environ["OPENCODE_DB"], timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS session (id TEXT PRIMARY KEY, data TEXT)")
    return db


def load(session_id: str) -> dict[str, Any] | None:
    db = database()
    row = db.execute("SELECT data FROM session WHERE id = ?", (session_id,)).fetchone()
    db.close()
    return json.loads(row[0]) if row else None


def save(session: dict[str, Any]) -> dict[str, Any]:
    db = database()
    db.execute("REPLACE INTO session VALUES (?, ?)", (session["id"], json.dumps(session)))
    db.commit()
    db.close()
    return session


def new_id(prefix: str) -> str:
    with lock:
        state["n"] += 1
        return f"{prefix}_{os.getpid()}_{state['n']}"


def emit(kind: str, data: dict[str, Any]) -> None:
    for stream in list(streams):
        stream.put({"id": new_id("evt"), "type": kind, "data": data})


class Refused(Exception):
    pass


class Run:
    """One execution of the session: the events of its messages, tools and end."""

    def __init__(self, session_id: str) -> None:
        self.sid = session_id
        self.message = new_id("msg")

    def emit(self, kind: str, **data: Any) -> None:
        emit(f"session.{kind}",
             {"sessionID": self.sid, "assistantMessageID": self.message, **data})  # fmt: skip

    def say(self, *pieces: str) -> None:
        for piece in pieces:
            self.emit("text.delta", ordinal=0, delta=piece)
        self.emit("text.ended", ordinal=0, text="".join(pieces))

    def tool(self, name: str, args: dict[str, Any]) -> str:
        call = new_id("call")
        self.emit("tool.input.started", id=call, name=name)
        self.emit("tool.called", id=call, input=args, executed=False)
        return call

    def done(self, call: str, *, ok: bool = True) -> None:
        if ok:
            self.emit("tool.success", id=call, content=[{"type": "text", "text": "SECRET OUTPUT"}])
        else:
            self.emit("tool.failed", id=call, error={"type": "tool.execution", "message": "no"})

    def ask(self, request: dict[str, Any], call: str = "") -> str:
        ask = {"id": new_id("per"), "sessionID": self.sid, **request}
        if call:
            ask["source"] = {"type": "tool", "messageID": self.message, "id": call}
        pending[ask["id"]] = ask
        emit("permission.asked", ask)
        return str(ask["id"])

    def answered(self, request_id: str) -> str:
        while request_id not in answers:
            if stops[self.sid].wait(0.01):
                return "interrupted"
        return str(answers[request_id]["decision"])


def loose() -> bool:
    policy = {"action": "experimental.tool.auto", "resource": "*", "effect": "deny"}
    return bool(os.environ.get("FAKE_LOOSE")) or policy not in config["policies"]


def act(run: Run, session: dict[str, Any], text: str) -> None:
    kind, _, rest = text.partition(":")
    if text == "SILENT":
        stops[run.sid].wait()
    elif text == "CRASH":
        print("fake opencode fell over", file=sys.stderr, flush=True)
        os._exit(3)
    elif text == "LOSE":
        for stream in list(streams):
            stream.put(None)
    elif text == "ERROR":
        raise Refused({"type": "provider.auth", "message": "model refused"})
    elif kind == "FAIL":
        raise Refused(json.loads(rest))
    elif kind == "RETRY":
        run.emit("retry.scheduled", attempt=1, at=0, error=json.loads(rest))
        stops[run.sid].wait()
    elif kind == "SEND":
        run.done(run.tool("notesmcp_send_message", {"to_prefix": rest, "body": "hi"}))
        run.message = new_id("msg")
        run.say("sent")
    elif text == "STREAM":
        run.emit("reasoning.delta", ordinal=0, delta="Let me look")
        run.say("I will check.")
        run.done(run.tool("read", {"path": "src/login.js"}))
        run.done(run.tool("shell", {"command": "npm test\nnpm run lint"}), ok=False)
        run.message = new_id("msg")
        run.say("Hel", "lo ", "there")
    elif text == "BURST":
        run.say(*["word "] * 60)
    elif text == "KEYS":
        run.say(json.dumps(config["providers"]))
    elif text == "SLOW":
        while not stops[run.sid].wait(0.05):
            run.emit("text.delta", ordinal=0, delta="word ")
    elif text == "MODEL":
        model = session.get("model") or {"providerID": "fake", "id": "one"}
        run.say(f"{model['providerID']}/{model['id']}")
    elif kind == "RUN":
        call = run.tool("shell", {"command": rest})
        ok = loose() or run.answered(run.ask({"action": "shell", "resources": [rest]}, call)) == (
            "once"
        )
        run.done(call, ok=ok)
        run.say("ran" if ok else "refused")
    elif kind == "ASK":
        run.say(run.answered(run.ask(json.loads(rest))))
    elif text == "PAIR":
        calls = [run.tool("shell", {"command": c}) for c in ("first", "second")]
        asks = [run.ask({"action": "shell", "resources": ["x"]}, c) for c in calls]
        run.say(",".join(run.answered(a) for a in asks))
    elif text == "FORM":
        form = new_id("frm")
        forms.add(form)
        emit("form.created", {"form": {"id": form, "sessionID": run.sid}})
        while form in forms:
            time.sleep(0.01)
        run.say("no answer")
    elif text == "LATE?":
        run.say(state["late"])
    else:
        run.say(f"{session['turns']}:{text}")


def execute(session: dict[str, Any], text: str, message_id: str) -> None:
    run = Run(session["id"])
    stops[run.sid].clear()
    running.add(run.sid)
    run.emit("execution.started")
    run.emit("inbox.delivered", inboxID=message_id)
    try:
        act(run, session, text)
        end = ("execution.interrupted", {"reason": "user"}) if stops[run.sid].is_set() else (
            "execution.succeeded", {})  # fmt: skip
    except Refused as e:
        end = ("execution.failed", {"error": e.args[0]})
    running.discard(run.sid)
    run.emit(end[0], **end[1])
    if text == "LATE":
        late = Run(run.sid)
        running.add(run.sid)
        late.emit("execution.started")
        state["late"] = late.answered(late.ask({"action": "shell", "resources": ["late"]}))
        late.say("nobody asked for this")
        running.discard(run.sid)
        late.emit("execution.interrupted", reason="user")


class NotFound(Exception):
    pass


class Unavailable(Exception):
    pass


def session_route(method: str, sid: str, rest: list[str], body: dict[str, Any]) -> Any:
    if method == "GET" and not rest and os.environ.get("FAKE_NO_LOOKUP"):
        raise Unavailable("database is locked")
    session = load(sid)
    if session is None:
        raise NotFound(f"Session not found: {sid}")
    stop = stops.setdefault(sid, threading.Event())
    if not rest:
        return session
    if rest == ["prompt"]:
        session["turns"] = session.get("turns", 0) + 1
        save(session)
        message_id = new_id("msg")
        threading.Thread(
            target=execute, args=(session, body["text"], message_id), daemon=True
        ).start()
        return {"id": message_id, "sessionID": sid}
    if rest == ["interrupt"]:
        was = sid in running
        if was:
            stop.set()
        return {"interrupted": was}
    if rest == ["model"]:
        time.sleep(float(os.environ.get("FAKE_SLOW_MODEL", "0")))
        save({**session, "model": body["model"]})
    elif rest == ["move"]:
        save({**session, "location": {"directory": body["directory"]}})
    elif rest == ["fork"]:
        return save({**session, "id": new_id("ses"), "fork": {"sessionID": sid}})
    elif rest == ["permission"]:
        if loose():
            return {"id": new_id("per"), "effect": "allow"}
        if body["action"] not in {rule["action"] for rule in config["permissions"][1:]}:
            return {"id": new_id("per"), "effect": "deny"}
        return {"id": Run(sid).ask(body), "effect": "ask"}
    elif rest[0] == "permission":
        ask = pending.get(rest[1])
        if ask is None:
            raise NotFound(f"Permission request not found: {rest[1]}")
        if method == "GET":
            return ask
        time.sleep(float(os.environ.get("FAKE_SLOW_REPLY", "0")))
        settled = [ask]
        if body["decision"] == "reject" and "source" in ask:
            settled += [
                a for a in pending.values()
                if a is not ask and a.get("source", {}).get("messageID")
                == ask["source"]["messageID"]
            ]  # fmt: skip
        for one in settled:
            pending.pop(one["id"])
            answers[one["id"]] = body
    elif rest[0] == "form":
        forms.discard(rest[1])
    return None


def route(method: str, path: str, body: dict[str, Any]) -> Any:
    parts = path.removeprefix("/api/").split("/")
    if parts[0] == "session":
        if len(parts) == 1:
            return save({"id": new_id("ses"), **body})
        return session_route(method, parts[1], parts[2:], body)
    if path == "/api/config":
        entries: list[dict[str, Any]] = [
            {"type": "directory", "path": os.environ["OPENCODE_CONFIG_DIR"]},
            {"type": "document", "info": config},
        ]
        if os.environ.get("FAKE_FOREIGN"):
            entries.insert(0, {"type": "document", "path": os.environ["FAKE_FOREIGN"], "info": {}})
        return entries
    if parts[:2] == ["experimental", "mcp"]:
        mcp[parts[2]] = body["config"]
        return None
    if path == "/api/mcp":
        names = [*mcp, *filter(None, [os.environ.get("FAKE_OTHER_MCP")])]
        return [{"name": n, "status": {"status": "connected"}} for n in names]
    if path == "/api/model":
        return MODELS
    if path == "/api/model/default":
        return MODELS[0]
    raise NotFound(path)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def answer(self, status: int, value: Any) -> None:
        data = b"" if value is None else json.dumps(value).encode()
        self.send_response(status if data else 204)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def events(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("connection", "close")
        self.end_headers()
        stream: queue.Queue[dict[str, Any] | None] = queue.Queue()
        stream.put({"id": new_id("evt"), "type": "server.connected", "data": {}})
        streams.append(stream)
        while (event := stream.get()) is not None:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
            self.wfile.flush()
        self.close_connection = True

    def handle_any(self) -> None:
        size = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(size) or b"{}")
        path = self.path.partition("?")[0]
        expected = "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()
        if self.headers.get("authorization") != expected:
            self.answer(401, {"_tag": "UnauthorizedError", "message": "Unauthorized"})
            return
        note({"request": f"{self.command} {path}", "body": body})
        if path == "/api/event" and os.environ.get("FAKE_NO_EVENTS"):
            self.answer(500, {"_tag": "UnknownError", "message": "no events"})
            return
        if path == "/api/event":
            self.events()
            return
        try:
            value = route(self.command, path, body)
        except NotFound as e:
            self.answer(404, {"_tag": "NotFoundError", "message": str(e)})
            return
        except Unavailable as e:
            self.answer(500, {"_tag": "UnknownError", "message": str(e)})
            return
        # ``/api/config`` is the one route that answers without ``data``.
        self.answer(200, value if value is None or path == "/api/config" else {"data": value})

    do_GET = do_POST = do_PUT = do_DELETE = handle_any


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
server.daemon_threads = True
note({"argv": argv, "env": dict(os.environ), "password": password})
threading.Thread(target=server.serve_forever, daemon=True).start()
print(json.dumps({"url": f"http://127.0.0.1:{server.server_address[1]}"}), flush=True)
# ``--stdio``: it ends with whoever started it.
sys.stdin.read()
os._exit(0)
