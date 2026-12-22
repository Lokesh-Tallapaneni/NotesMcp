"""A stand-in for ``claude -p --input-format stream-json``: one process, many turns.

Each user message picks a behaviour: ``SILENT`` never answers, ``ERROR`` ends the turn with an
error, ``CRASH`` exits, ``SPAWN`` starts a sleeping child and answers with its pid,
``SEND:<prefix>`` reports a send_message tool call to that prefix, ``STREAM`` streams thinking,
text pieces and two tool calls (one failing) the way ``--include-partial-messages`` does,
``SLOW`` streams words for 30 s unless an ``interrupt`` control request ends it the way Claude
Code does (an error result), ``MODEL`` answers with the model in use (``initialize`` lists
``fake-one`` and ``fake-two``; ``set_model`` refuses any other), ``ASK:<tool>:<path>`` asks
``can_use_tool`` and answers with the behaviour it was given, ``HELPERS`` runs two helper agents
inside the turn the way Claude Code 2.1.349 reports them (one finishes, one fails),
``HELPER_ASK`` has a helper ask ``can_use_tool`` (naming itself by ``agent_id``),
``HELPER_SLOW`` keeps a helper working until an interrupt stops it, ``LEFTOVER`` answers and
then prints a stale result and a stale ``can_use_tool`` after its turn (what a helper moved to
the background would do), ``STALE?`` answers with how that stale question was answered,
``ENV`` answers with ``CLAUDE_CODE_DISABLE_BACKGROUND_TASKS``, anything else is echoed as
``<turn>:<text>``. ``FAKE_ARGV_FILE`` records the arguments; ``FAKE_GARBAGE`` prints junk first.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time

inbox: queue.Queue[dict[str, object]] = queue.Queue()


def emit(event: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def delta(kind: str, field: str, value: str) -> None:
    emit({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
          "delta": {"type": kind, field: value}}})  # fmt: skip


def tool(tool_id: str, name: str, args: dict[str, object]) -> None:
    emit(
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_start",
                "index": 1,
                "content_block": {"type": "tool_use", "id": tool_id, "name": name, "input": {}},
            },
        }
    )
    emit({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": tool_id, "name": name, "input": args}]}})  # fmt: skip


def tool_result(tool_id: str, output: str, *, error: bool) -> None:
    emit({"type": "user", "message": {"content": [{"type": "tool_result",
          "tool_use_id": tool_id, "content": output, "is_error": error}]}})  # fmt: skip


def stream() -> None:
    delta("thinking_delta", "thinking", "Let me look")
    tool("tu1", "Read", {"file_path": "src/login.js"})
    tool_result("tu1", "SECRET FILE CONTENT", error=False)
    tool("tu2", "Bash", {"command": "npm test\nnpm run lint"})
    tool_result("tu2", "SECRET TEST OUTPUT", error=True)
    for piece in ("Hel", "lo ", "there"):
        delta("text_delta", "text", piece)
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Hello there"}]}})


def helper_started(tool_id: str, task: str, description: str) -> None:
    """The agent starts a helper (the Agent tool); Claude Code reports it as a task."""
    tool(tool_id, "Agent", {"description": description, "prompt": "do it"})
    emit({"type": "system", "subtype": "task_started", "task_id": task, "tool_use_id": tool_id,
          "description": description, "task_type": "local_agent"})  # fmt: skip


def helper_tool(parent: str, tool_id: str, command: str) -> None:
    """A tool call of the helper's own: it carries the helper's Agent call as its parent."""
    block = {"type": "tool_use", "id": tool_id, "name": "Bash", "input": {"command": command}}
    emit({"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [block]}})


def helper_tool_done(parent: str, tool_id: str) -> None:
    block = {"type": "tool_result", "tool_use_id": tool_id, "content": "ok", "is_error": False}
    emit({"type": "user", "parent_tool_use_id": parent, "message": {"content": [block]}})


def helper_ended(tool_id: str, task: str, status: str) -> None:
    emit({"type": "system", "subtype": "task_notification", "task_id": task,
          "tool_use_id": tool_id, "status": status, "summary": "finished"})  # fmt: skip
    tool_result(tool_id, "helper report", error=status != "completed")


def helpers() -> None:
    helper_started("tu-h1", "task-1", "Check the web pages")
    helper_started("tu-h2", "task-2", "Check the app")
    helper_tool("tu-h1", "tu-c1", "npm test")
    helper_tool("tu-h2", "tu-c2", "gradle test")
    helper_tool_done("tu-h1", "tu-c1")
    helper_tool_done("tu-h2", "tu-c2")
    helper_ended("tu-h1", "task-1", "completed")
    helper_ended("tu-h2", "task-2", "failed")
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Both done"}]}})


def helper_ask() -> str:
    helper_started("tu-h1", "task-1", "Check the web pages")
    helper_tool("tu-h1", "tu-c1", "rm -rf build")
    emit({"type": "control_request", "request_id": "ask-h", "request": {
        "subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "rm -rf build"},
        "tool_use_id": "tu-c1", "agent_id": "task-1"}})  # fmt: skip
    answer = wait_answer()
    helper_tool_done("tu-h1", "tu-c1")
    helper_ended("tu-h1", "task-1", "completed")
    return answer


def helper_slow(session: str) -> None:
    helper_started("tu-h1", "task-1", "Run the long tests")
    helper_tool("tu-h1", "tu-c1", "sleep 60")
    while True:
        message = inbox.get()
        if message.get("type") == "control_request":
            control_response(message)
            helper_ended("tu-h1", "task-1", "stopped")
            emit({"type": "result", "subtype": "error_during_execution", "is_error": True,
                  "session_id": session})  # fmt: skip
            return
        inbox.put(message)
        time.sleep(0.01)


def wait_answer() -> str:
    while True:
        message = inbox.get()
        if message.get("type") == "control_response":
            response = message["response"]  # type: ignore[index]
            return str(response["response"]["behavior"])  # type: ignore[index]
        inbox.put(message)
        time.sleep(0.01)


def read_stdin() -> None:
    for line in sys.stdin:
        inbox.put(json.loads(line))
    inbox.put({"type": "eof"})


MODELS = [
    {"value": "fake-one", "displayName": "Fake One", "description": "The first"},
    {"value": "fake-two", "displayName": "Fake Two", "description": "The second"},
]
state: dict[str, object] = {"model": None}


def control_response(request: dict[str, object]) -> None:
    body = request.get("request") or {}
    subtype = body.get("subtype") if isinstance(body, dict) else None
    answer: dict[str, object] = {}
    if subtype == "initialize":
        answer = {"models": MODELS}
    elif subtype == "set_model":
        model = body.get("model")  # type: ignore[union-attr]
        if model not in ("default", *(m["value"] for m in MODELS)):
            error = {"subtype": "error", "request_id": request["request_id"],
                     "error": f"unknown model {model}"}  # fmt: skip
            emit({"type": "control_response", "response": error})
            return
        state["model"] = None if model == "default" else model
        answer = {"model": model}
    ok = {"subtype": "success", "request_id": request["request_id"], "response": answer}
    emit({"type": "control_response", "response": ok})


def ask(tool: str, path: str) -> str:
    """Ask before a tool, as Claude Code does with ``--permission-prompt-tool stdio``."""
    args = {"command": path} if tool == "Bash" else {"file_path": path}
    emit({"type": "control_request", "request_id": "ask-1", "request": {
        "subtype": "can_use_tool", "tool_name": tool, "input": args,
        "tool_use_id": "tu-ask"}})  # fmt: skip
    return wait_answer()


def slow(session: str) -> None:
    """Words until an interrupt; other input waits for the next turn, as in Claude Code."""
    held: list[dict[str, object]] = []
    for n in range(600):
        delta("text_delta", "text", f"word{n} ")
        try:
            message = inbox.get(timeout=0.05)
        except queue.Empty:
            continue
        if message.get("type") == "control_request":
            control_response(message)
            emit({"type": "user", "message": {"role": "user", "content": [
                {"type": "text", "text": "[Request interrupted by user]"}]}})  # fmt: skip
            emit({"type": "result", "subtype": "error_during_execution", "is_error": True,
                  "session_id": session})  # fmt: skip
            break
        held.append(message)
    else:
        emit({"type": "result", "subtype": "success", "is_error": False,
              "result": "all words", "session_id": session})  # fmt: skip
    for message in held:
        inbox.put(message)


def main() -> None:
    argv = sys.argv[1:]
    if os.environ.get("FAKE_ARGV_FILE"):
        with open(os.environ["FAKE_ARGV_FILE"], "a", encoding="utf-8") as f:
            f.write(json.dumps(argv) + "\n")
    session = argv[argv.index("--resume") + 1] if "--resume" in argv else "fake-session-1"
    if "--model" in argv:
        state["model"] = argv[argv.index("--model") + 1]
    if os.environ.get("FAKE_GARBAGE"):
        sys.stdout.write("not json at all\n")
        sys.stdout.buffer.write(b"\xff\xfe broken bytes\n")
        sys.stdout.flush()
    emit({"type": "system", "subtype": "init", "session_id": session})
    threading.Thread(target=read_stdin, daemon=True).start()
    turn = 0
    while True:
        message = inbox.get()
        if message["type"] == "eof":
            return
        if message["type"] == "control_request":
            control_response(message)  # an interrupt between turns has nothing to stop
            continue
        if message["type"] == "control_response":
            # The answer to a question asked after a turn ended (``LEFTOVER``).
            state["stale"] = message["response"]["response"]["behavior"]  # type: ignore[index]
            continue
        text = message["message"]["content"]  # type: ignore[index]
        turn += 1
        if text == "SILENT":
            time.sleep(3600)
        if text == "CRASH":
            sys.exit(3)
        if text.startswith("RUN:"):
            ran = ask("Bash", text[4:]) == "allow"
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": "ran" if ran else "refused", "session_id": session})  # fmt: skip
            continue
        if text == "MODEL" or text.startswith("ASK:"):
            _, tool, path = text.split(":", 2) if text != "MODEL" else ("", "", "")
            answer = str(state["model"] or "default") if text == "MODEL" else ask(tool, path)
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": answer, "session_id": session})  # fmt: skip
            continue
        if text == "ERROR":
            emit(
                {"type": "result", "subtype": "error", "is_error": True, "result": "model refused"}
            )
            continue
        if text == "LIMIT":
            # Today's CLI: a rejected rate-limit window, then an error result in words.
            info = {"status": "rejected", "resetsAt": 1900000000, "rateLimitType": "five_hour"}
            emit({"type": "rate_limit_event", "rate_limit_info": info})
            emit({"type": "result", "subtype": "success", "is_error": True,
                  "result": "You've hit your limit \u00b7 resets 5pm (UTC)"})  # fmt: skip
            continue
        if text == "OLD_LIMIT":
            emit({"type": "result", "subtype": "success", "is_error": True,
                  "result": "Claude AI usage limit reached|1900003600"})  # fmt: skip
            continue
        if text == "SPAWN":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"])
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": str(child.pid), "session_id": session})  # fmt: skip
            continue
        if text.startswith("SEND:"):
            emit({"type": "assistant", "message": {"content": [{
                "type": "tool_use", "name": "mcp__notesmcp__send_message",
                "input": {"to_prefix": text[5:], "body": "hi"}}]}})  # fmt: skip
            emit({"type": "result", "subtype": "success", "is_error": False, "result": "sent"})
            continue
        if text == "SLOW":
            slow(session)
            continue
        if text == "HELPERS":
            helpers()
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": "Both done", "session_id": session})  # fmt: skip
            continue
        if text == "HELPER_ASK":
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": helper_ask(), "session_id": session})  # fmt: skip
            continue
        if text == "HELPER_SLOW":
            helper_slow(session)
            continue
        if text == "LEFTOVER":
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": "first", "session_id": session})  # fmt: skip
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": "stale answer", "session_id": session})  # fmt: skip
            emit({"type": "control_request", "request_id": "ask-stale", "request": {
                "subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "ls"},
                "tool_use_id": "tu-stale"}})  # fmt: skip
            continue
        if text in ("STALE?", "ENV"):
            answer = (
                str(state.get("stale"))
                if text == "STALE?"
                else os.environ.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS", "unset")
            )
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": answer, "session_id": session})  # fmt: skip
            continue
        if text == "STREAM":
            stream()
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": "Hello there", "session_id": session})  # fmt: skip
            continue
        emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "..."}]}})
        emit({"type": "result", "subtype": "success", "is_error": False,
              "result": f"{turn}:{text}", "session_id": session})  # fmt: skip


if __name__ == "__main__":
    main()
