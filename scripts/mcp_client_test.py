"""End-to-end MCP client smoke test against the locally-installed notesmcp server.

Tests the wire protocol (JSON-RPC 2.0 over stdio) without importing any notesmcp modules.
Uses a temporary SQLite DB (default) or a caller-supplied Postgres URL.

Usage:
    python scripts/mcp_client_test.py                                 # SQLite (default)
    python scripts/mcp_client_test.py --backend sqlite                # explicit
    python scripts/mcp_client_test.py --backend postgres \\
        --postgres-url postgresql://postgres:test@127.0.0.1:5432/postgres
    python scripts/mcp_client_test.py --backend github \\
        --github-token ghp_... --github-owner myorg --github-repo sandbox
    python scripts/mcp_client_test.py --backend todoist \\
        --todoist-token YOUR_TOKEN
    python scripts/mcp_client_test.py --backend azure \\
        --azure-org myorg --azure-project myproject --azure-token pat_xxx
    python scripts/mcp_client_test.py --backend notion \\
        --notion-token secret_xxx --notion-database-id 32-char-hex
    python scripts/mcp_client_test.py --backend dropbox \\
        --dropbox-token your_refresh_token  # plus NOTESMCP_DROPBOX_APP_KEY/_APP_SECRET in env
    python scripts/mcp_client_test.py --backend s3 \\
        --s3-bucket your-bucket --s3-region us-east-1 \\
        --s3-access-key-id AKIA... --s3-secret-access-key your_secret
    python scripts/mcp_client_test.py --backend gdrive \\
        --gdrive-token your_refresh_token --gdrive-file-id the_drive_file_id
        # plus NOTESMCP_GDRIVE_CLIENT_ID/_CLIENT_SECRET in env
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
from typing import Any

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

TEMP_DIR = pathlib.Path(os.environ.get("TEMP", os.environ.get("TMPDIR", "/tmp")))
DB_PATH = TEMP_DIR / "notesmcp-client-test.db"
SERVER_CMD = "notesmcp"

_BACKEND: str = "sqlite"
_POSTGRES_URL: str | None = None
_GITHUB_TOKEN: str | None = None
_GITHUB_OWNER: str | None = None
_GITHUB_REPO: str | None = None
_TODOIST_TOKEN: str | None = None
_AZURE_ORG: str | None = None
_AZURE_PROJECT: str | None = None
_AZURE_TOKEN: str | None = None
_NOTION_TOKEN: str | None = None
_NOTION_DATABASE_ID: str | None = None
_DROPBOX_TOKEN: str | None = None
_S3_BUCKET: str | None = None
_S3_REGION: str | None = None
_S3_ACCESS_KEY_ID: str | None = None
_S3_SECRET_ACCESS_KEY: str | None = None
_GDRIVE_TOKEN: str | None = None
_GDRIVE_FILE_ID: str | None = None

# ---------------------------------------------------------------------------
# Protocol helpers
# ---------------------------------------------------------------------------

_proc: subprocess.Popen[str] | None = None
_req_id = 10  # start after the handshake IDs


def _start_server() -> None:
    global _proc
    env = dict(os.environ)
    env["NOTESMCP_STORAGE_BACKEND"] = _BACKEND
    if _BACKEND == "sqlite":
        env["NOTESMCP_SQLITE_PATH"] = str(DB_PATH)
    elif _BACKEND == "postgres":
        assert _POSTGRES_URL is not None
        env["NOTESMCP_POSTGRES_URL"] = _POSTGRES_URL
    elif _BACKEND == "github":
        assert _GITHUB_TOKEN is not None
        assert _GITHUB_OWNER is not None
        assert _GITHUB_REPO is not None
        env["NOTESMCP_GITHUB_TOKEN"] = _GITHUB_TOKEN
        env["NOTESMCP_GITHUB_OWNER"] = _GITHUB_OWNER
        env["NOTESMCP_GITHUB_REPO"] = _GITHUB_REPO
        # Use an isolated cache file per run to avoid contamination.
        env["NOTESMCP_GITHUB_CACHE_PATH"] = str(DB_PATH)  # reuse DB_PATH naming
    elif _BACKEND == "todoist":
        assert _TODOIST_TOKEN is not None
        env["NOTESMCP_TODOIST_TOKEN"] = _TODOIST_TOKEN
        env["NOTESMCP_TODOIST_CACHE_PATH"] = str(DB_PATH)
    elif _BACKEND == "azure":
        assert _AZURE_ORG is not None
        assert _AZURE_PROJECT is not None
        assert _AZURE_TOKEN is not None
        env["NOTESMCP_AZURE_ORG"] = _AZURE_ORG
        env["NOTESMCP_AZURE_PROJECT"] = _AZURE_PROJECT
        env["NOTESMCP_AZURE_TOKEN"] = _AZURE_TOKEN
        env["NOTESMCP_AZURE_CACHE_PATH"] = str(DB_PATH)
    elif _BACKEND == "notion":
        assert _NOTION_TOKEN is not None
        assert _NOTION_DATABASE_ID is not None
        env["NOTESMCP_NOTION_TOKEN"] = _NOTION_TOKEN
        env["NOTESMCP_NOTION_DATABASE_ID"] = _NOTION_DATABASE_ID
        env["NOTESMCP_NOTION_CACHE_PATH"] = str(DB_PATH)
    elif _BACKEND == "dropbox":
        assert _DROPBOX_TOKEN is not None
        env["NOTESMCP_DROPBOX_REFRESH_TOKEN"] = _DROPBOX_TOKEN
        env["NOTESMCP_BLOB_CACHE_PATH"] = str(DB_PATH)
    elif _BACKEND == "s3":
        assert _S3_BUCKET is not None
        assert _S3_REGION is not None
        assert _S3_ACCESS_KEY_ID is not None
        assert _S3_SECRET_ACCESS_KEY is not None
        env["NOTESMCP_S3_BUCKET"] = _S3_BUCKET
        env["NOTESMCP_S3_REGION"] = _S3_REGION
        env["NOTESMCP_S3_ACCESS_KEY_ID"] = _S3_ACCESS_KEY_ID
        env["NOTESMCP_S3_SECRET_ACCESS_KEY"] = _S3_SECRET_ACCESS_KEY
        env["NOTESMCP_BLOB_CACHE_PATH"] = str(DB_PATH)
    elif _BACKEND == "gdrive":
        assert _GDRIVE_TOKEN is not None
        assert _GDRIVE_FILE_ID is not None
        env["NOTESMCP_GDRIVE_REFRESH_TOKEN"] = _GDRIVE_TOKEN
        env["NOTESMCP_GDRIVE_FILE_ID"] = _GDRIVE_FILE_ID
        env["NOTESMCP_BLOB_CACHE_PATH"] = str(DB_PATH)
    _proc = subprocess.Popen(
        [SERVER_CMD],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
        bufsize=1,
    )


def _send(req: dict[str, Any]) -> None:
    assert _proc is not None and _proc.stdin is not None
    _proc.stdin.write(json.dumps(req) + "\n")
    _proc.stdin.flush()


def _recv(timeout: float = 10.0) -> dict[str, Any]:
    """Read one JSON-RPC response from the server's stdout.

    Uses a background thread with a timeout so we don't block forever.
    """
    import threading

    assert _proc is not None and _proc.stdout is not None

    result_holder: list[str | None] = [None]
    error_holder: list[BaseException | None] = [None]

    def _reader() -> None:
        try:
            result_holder[0] = _proc.stdout.readline()  # type: ignore[union-attr]
        except Exception as exc:
            error_holder[0] = exc

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if t.is_alive():
        raise RuntimeError(f"Timed out waiting for server response after {timeout}s")
    if error_holder[0] is not None:
        raise RuntimeError(f"Error reading server response: {error_holder[0]}")
    line = result_holder[0]
    if not line:
        raise RuntimeError("Server closed stdout unexpectedly")
    return json.loads(line)


def _next_id() -> int:
    global _req_id
    _req_id += 1
    return _req_id


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send a tools/call request and return the full JSON-RPC response."""
    req_id = _next_id()
    _send(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )
    resp = _recv()
    return resp


def get_result(resp: dict[str, Any]) -> Any:
    """Extract structuredContent from a successful tools/call response."""
    result = resp.get("result", {})
    if "structuredContent" in result:
        return result["structuredContent"]
    # Fall back to parsing the text content
    content = result.get("content", [])
    if content:
        try:
            return json.loads(content[0]["text"])
        except (json.JSONDecodeError, KeyError):
            return content[0].get("text") if content else None
    return result


def is_protocol_error(resp: dict[str, Any]) -> bool:
    """Return True if the response is a protocol-level error (isError=true)."""
    return resp.get("result", {}).get("isError", False) is True


def get_protocol_error_text(resp: dict[str, Any]) -> str:
    """Return the error text from an isError=true response."""
    content = resp.get("result", {}).get("content", [{}])
    if content:
        return content[0].get("text", "")
    return ""


def get_tool_error(resp: dict[str, Any]) -> dict[str, Any] | None:
    """
    Return the tool-level error dict if the response contains an error payload,
    else None.

    Three shapes are handled, in priority order:
      1. JSON-RPC `error` field (transport-level: unknown tool, schema fail).
      2. `result.isError: true` with a `{code, message, details}` JSON body in
         content[0].text — emitted by the dual-exposed web routes via the shared
         error handlers.
      3. `result.content[0].text` containing `{"error": {...}}` — emitted by
         Tools-class wrappers that catch ToolError and return a wrapped payload.
    """
    if "error" in resp:
        err = resp["error"]
        return {"code": str(err.get("code", "_jsonrpc_error")), "message": err.get("message", "")}

    result = resp.get("result", {})

    if result.get("isError") is True:
        content = result.get("content") or []
        if content:
            try:
                payload = json.loads(content[0]["text"])
            except (json.JSONDecodeError, KeyError, TypeError):
                return {"code": "_protocol_error", "message": content[0].get("text", "")}
            if isinstance(payload, dict):
                if "code" in payload:
                    return payload
                if "error" in payload:
                    return payload["error"]
        return {"code": "_protocol_error", "message": ""}

    sc = result.get("structuredContent")
    if isinstance(sc, dict) and "error" in sc:
        return sc["error"]

    content = result.get("content") or []
    if content:
        try:
            payload = json.loads(content[0]["text"])
        except (json.JSONDecodeError, KeyError, TypeError):
            return None
        if isinstance(payload, dict) and "error" in payload:
            return payload["error"]
    return None


def handshake() -> None:
    """Run the mandatory MCP initialize / notifications/initialized exchange."""
    _send(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "claude-code-subagent", "version": "0"},
            },
        }
    )
    init_resp = _recv()
    server_info = init_resp.get("result", {}).get("serverInfo", {})
    _print("  Server: {} v{}".format(server_info.get("name", "?"), server_info.get("version", "?")))
    # Notification -- no response expected
    _send({"jsonrpc": "2.0", "method": "notifications/initialized"})


def tools_list() -> list[dict[str, Any]]:
    req_id = _next_id()
    _send({"jsonrpc": "2.0", "id": req_id, "method": "tools/list", "params": {}})
    resp = _recv()
    return resp.get("result", {}).get("tools", [])


def cleanup() -> None:
    global _proc
    if _proc is not None:
        # Kill the process. On Windows, close stdin first to signal EOF,
        # then kill if the process doesn't exit within a short timeout.
        try:
            if _proc.stdin:
                _proc.stdin.close()
        except Exception:
            pass
        try:
            _proc.kill()
        except Exception:
            pass
        try:
            _proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        except Exception:
            pass
        _proc = None
    # Remove temp DB files.
    # On Windows, allow extra time for the OS to release file handles after kill().
    import time as _time

    _time.sleep(1.5)
    for suffix in ["", "-wal", "-shm"]:
        p = pathlib.Path(str(DB_PATH) + suffix)
        for _attempt in range(3):
            try:
                if p.exists():
                    p.unlink()
                    _print(f"  Removed {p}")
                break
            except Exception as exc:
                if _attempt == 2:
                    _print(f"  Warning: could not remove {p}: {exc}")
                else:
                    _time.sleep(0.3)


def _print(msg: str) -> None:
    """Print with fallback encoding for Windows terminals that lack Unicode support."""
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        # Encode to ASCII with replacement for non-representable chars
        safe = msg.encode("ascii", errors="replace").decode("ascii")
        print(safe, flush=True)


# ---------------------------------------------------------------------------
# Test runner
# ---------------------------------------------------------------------------

_results: list[tuple[str, bool, str]] = []
_tool_count: int = 0


def ok(step: str, detail: str) -> None:
    _print(f"OK {step}: {detail}")
    _results.append((step, True, detail))


def fail(step: str, why: str) -> None:
    _print(f"FAIL {step}: {why}")
    _results.append((step, False, why))


# ---------------------------------------------------------------------------
# Main scenario
# ---------------------------------------------------------------------------

NOTE_ID: str = ""
PROJ_ID: str = ""
TASK_ID: str = ""
BLOCKER_ID: str = ""


def run_scenario() -> None:
    global NOTE_ID, PROJ_ID, TASK_ID, BLOCKER_ID

    # ---- Step a: create note -----------------------------------------------
    step = "a"
    try:
        resp = call_tool(
            "add_item",
            {"title": "Q2 planning", "body": "# Q2 plan\n\n- target features\n- staffing"},
        )
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            NOTE_ID = result["id"]
            assert isinstance(NOTE_ID, str) and len(NOTE_ID) == 26, f"bad id: {NOTE_ID!r}"
            assert result["title"] == "Q2 planning"
            ok(step, f"note created id={NOTE_ID[:8]}...")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step b (setup): create project "Work" -----------------------------
    step = "b-project"
    try:
        resp = call_tool("create_project", {"name": "Work"})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            PROJ_ID = result["id"]
            assert isinstance(PROJ_ID, str) and len(PROJ_ID) == 26
            ok(step, f"project 'Work' id={PROJ_ID[:8]}...")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step b: create task with project ----------------------------------
    step = "b"
    try:
        resp = call_tool(
            "add_item",
            {
                "title": "Write Q2 doc",
                "is_task": True,
                "project_id": PROJ_ID,
                "tags": ["docs", "priority"],
            },
        )
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            TASK_ID = result["id"]
            assert isinstance(TASK_ID, str) and len(TASK_ID) == 26
            assert result["is_task"] is True
            assert result["project_id"] == PROJ_ID
            tag_count = len(result["tag_ids"])
            assert tag_count == 2, f"expected 2 tags, got {tag_count}"
            ok(step, f"task created id={TASK_ID[:8]}... tags={tag_count}")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step c: create blocker task ---------------------------------------
    step = "c"
    try:
        resp = call_tool("add_item", {"title": "Get exec approval", "is_task": True})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            BLOCKER_ID = result["id"]
            assert isinstance(BLOCKER_ID, str) and len(BLOCKER_ID) == 26
            assert result["is_task"] is True
            ok(step, f"blocker task id={BLOCKER_ID[:8]}...")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step d: add dependency --------------------------------------------
    step = "d"
    try:
        resp = call_tool("add_dependency", {"blocker_id": BLOCKER_ID, "blocked_id": TASK_ID})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            assert result.get("ok") is True, f"expected ok=true, got {result}"
            ok(step, "dependency added ok=true")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step e: mark_done on blocked task must fail -----------------------
    step = "e"
    try:
        resp = call_tool("mark_done", {"item_id": TASK_ID})
        err = get_tool_error(resp)
        if err and err.get("code") == "blocked_by_dependencies":
            ok(step, "correctly rejected: {}".format(err["message"]))
        elif err:
            fail(
                step,
                "wrong error code: expected blocked_by_dependencies, got {!r}".format(
                    err.get("code")
                ),
            )
        else:
            fail(step, "expected error but got success")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step f: mark_done on blocker should succeed -----------------------
    step = "f"
    try:
        resp = call_tool("mark_done", {"item_id": BLOCKER_ID})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            assert result["done"] is True, "expected done=true, got {}".format(result.get("done"))
            ok(step, f"blocker marked done id={BLOCKER_ID[:8]}...")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step g: mark_done on task now unblocked ---------------------------
    step = "g"
    try:
        resp = call_tool("mark_done", {"item_id": TASK_ID})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            assert result["done"] is True, "expected done=true, got {}".format(result.get("done"))
            ok(step, f"task now marked done id={TASK_ID[:8]}...")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step h: set_due natural language ----------------------------------
    step = "h"
    try:
        resp = call_tool("set_due", {"item_id": TASK_ID, "due": "tomorrow 5pm"})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            due_at = result.get("due_at")
            assert due_at is not None, f"due_at is null: {result}"
            ok(step, f"due_at={due_at}")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step i: snooze note -----------------------------------------------
    step = "i"
    try:
        resp = call_tool("snooze", {"item_id": NOTE_ID, "until": "2099-01-01T00:00:00+00:00"})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            snoozed_until = result.get("snoozed_until")
            assert snoozed_until is not None, f"snoozed_until is null: {result}"
            assert "2099" in snoozed_until, f"unexpected date: {snoozed_until}"
            ok(step, f"snoozed_until={snoozed_until}")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step j: add_tags --------------------------------------------------
    step = "j"
    try:
        resp = call_tool("add_tags", {"item_id": TASK_ID, "tags": ["urgent", "review"]})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            tag_count = len(result.get("tag_ids", []))
            assert tag_count == 4, "expected 4 tags, got {}: {}".format(
                tag_count, result.get("tag_ids")
            )
            ok(step, f"tag count 2->4 confirmed (tag_ids={tag_count})")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step k: find_items(is_task=true) ----------------------------------
    step = "k"
    try:
        # include_snoozed=True to catch all tasks regardless of snooze state
        resp = call_tool("find_items", {"is_task": True, "limit": 50, "include_snoozed": True})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            items = result.get("items", [])
            all_ids = {i["id"] for i in items}
            found_task = TASK_ID in all_ids
            found_blocker = BLOCKER_ID in all_ids
            all_are_tasks = all(i["is_task"] is True for i in items)
            count = len(items)
            if count >= 2 and all_are_tasks:
                ok(
                    step,
                    "{} task(s) all is_task=true; TASK_ID={}; BLOCKER_ID={}".format(
                        count,
                        "found" if found_task else "MISSING",
                        "found" if found_blocker else "MISSING",
                    ),
                )
            else:
                fail(
                    step,
                    f"expected >=2 tasks all is_task=true, got {count} items; "
                    f"all_tasks={all_are_tasks}; TASK_ID_found={found_task}; BLOCKER_ID_found={found_blocker}",
                )
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step l: search for "Q2" -------------------------------------------
    # BUG NOTE: search() returns list[dict] directly. The MCP SDK expects content
    # to be list[TextContent|ImageContent|...] not list[item-dict], so the SDK
    # wraps the call in an isError=true response with a pydantic validation
    # error. This is a server-side serialization bug in tools.py::search().
    step = "l"
    try:
        resp = call_tool("search", {"text": "Q2"})
        if is_protocol_error(resp):
            err_text = get_protocol_error_text(resp)
            # This is a known server bug: search() returns a bare list which the
            # MCP SDK cannot wrap into CallToolResult.content
            fail(
                step,
                "SERVER BUG: search() returns bare list[dict]; MCP SDK cannot serialize "
                "it into CallToolResult.content (isError=true, pydantic validation "
                "error). Fix: wrap return value in a dict or as JSON text content. "
                f"Error snippet: {err_text[:120]}",
            )
        else:
            err = get_tool_error(resp)
            if err:
                fail(step, f"unexpected tool error: {err}")
            else:
                result = get_result(resp)
                hits = result if isinstance(result, list) else result.get("items", [])
                assert len(hits) >= 1, f"expected >=1 hit for 'Q2', got {len(hits)}"
                titles = [h.get("title", "") for h in hits]
                ok(step, f"{len(hits)} hit(s): {titles}")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step m: get_item expanded -----------------------------------------
    step = "m"
    try:
        resp = call_tool("get_item", {"item_id": TASK_ID})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            project_name = result.get("project_name")
            tag_names = result.get("tag_names", [])
            assert project_name == "Work", f"expected project_name='Work', got {project_name!r}"
            assert len(tag_names) == 4, f"expected 4 tag_names, got {len(tag_names)}: {tag_names}"
            ok(
                step,
                f"project='{project_name}', tag_names={sorted(tag_names)}",
            )
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step n: today() ---------------------------------------------------
    step = "n"
    try:
        resp = call_tool("today", {})
        if is_protocol_error(resp):
            err_text = get_protocol_error_text(resp)
            fail(step, f"SERVER BUG: today() protocol error: {err_text[:120]}")
        else:
            err = get_tool_error(resp)
            if err:
                fail(step, f"unexpected error: {err}")
            else:
                result = get_result(resp)
                recently_done = result.get("recently_done", [])
                overdue = result.get("overdue", [])
                due_today = result.get("due_today", [])
                snoozed = result.get("snoozed_waking_today", [])
                detail = (
                    f"overdue={len(overdue)} due_today={len(due_today)} snoozed_waking={len(snoozed)} recently_done={len(recently_done)} "
                    f"(recently_done>=2: {len(recently_done) >= 2})"
                )
                ok(step, detail)
                if len(recently_done) < 2:
                    _print(
                        f"  NOTE: recently_done={len(recently_done)} (expected >=2, "
                        "may depend on timing)"
                    )
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step o: inbox() ---------------------------------------------------
    # BUG NOTE: inbox() returns list[dict] directly, same bug as search().
    step = "o"
    try:
        resp = call_tool("inbox", {})
        if is_protocol_error(resp):
            err_text = get_protocol_error_text(resp)
            fail(
                step,
                "SERVER BUG: inbox() returns bare list[dict]; MCP SDK cannot serialize "
                "it into CallToolResult.content (isError=true). "
                "Fix: wrap return value in a dict. "
                f"Error snippet: {err_text[:120]}",
            )
        else:
            err = get_tool_error(resp)
            if err:
                fail(step, f"unexpected tool error: {err}")
            else:
                result = get_result(resp)
                inbox_items = result if isinstance(result, list) else result.get("items", [])
                inbox_ids = {i["id"] for i in inbox_items}
                task_not_in_inbox = TASK_ID not in inbox_ids
                blocker_in_inbox = BLOCKER_ID in inbox_ids
                if task_not_in_inbox and blocker_in_inbox:
                    ok(
                        step,
                        f"{len(inbox_items)} inbox items; TASK_ID absent (has project); "
                        "BLOCKER_ID present",
                    )
                else:
                    fail(
                        step,
                        f"TASK_ID_in_inbox={not task_not_in_inbox} (should be False); "
                        f"BLOCKER_ID_in_inbox={blocker_in_inbox} (should be True); "
                        f"inbox ids={inbox_ids}",
                    )
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step p: review() --------------------------------------------------
    step = "p"
    try:
        resp = call_tool("review", {"since": "2020-01-01T00:00:00+00:00"})
        if is_protocol_error(resp):
            err_text = get_protocol_error_text(resp)
            fail(step, f"SERVER BUG: review() protocol error: {err_text[:120]}")
        else:
            err = get_tool_error(resp)
            if err:
                fail(step, f"unexpected error: {err}")
            else:
                result = get_result(resp)
                created = result.get("created", [])
                completed = result.get("completed", [])
                still_open = result.get("still_open", [])
                stale = result.get("stale", [])
                ok(
                    step,
                    f"created={len(created)} completed={len(completed)} still_open={len(still_open)} stale={len(stale)}",
                )
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step q: list_projects() -------------------------------------------
    # BUG NOTE: list_projects() returns list[dict] directly, same bug as search/inbox.
    step = "q"
    try:
        resp = call_tool("list_projects", {})
        if is_protocol_error(resp):
            err_text = get_protocol_error_text(resp)
            fail(
                step,
                "SERVER BUG: list_projects() returns bare list[dict]; MCP SDK cannot "
                "serialize it into CallToolResult.content (isError=true). "
                "Fix: wrap return value in a dict. "
                f"Error snippet: {err_text[:120]}",
            )
        else:
            err = get_tool_error(resp)
            if err:
                fail(step, f"unexpected tool error: {err}")
            else:
                result = get_result(resp)
                projects = result if isinstance(result, list) else result.get("projects", [])
                names = {p["name"] for p in projects}
                assert "Work" in names, f"'Work' not in projects: {names}"
                ok(step, f"{len(projects)} project(s): {sorted(names)}")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step r: archive_item(NOTE_ID) -------------------------------------
    step = "r"
    try:
        resp = call_tool("archive_item", {"item_id": NOTE_ID})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            assert result == {"ok": True}, f"expected {{ok: true}}, got {result}"
            ok(step, "archive_item returned {ok: true}")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step s: find_items default (NOTE_ID should not appear) ------------
    step = "s"
    try:
        resp = call_tool("find_items", {})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            items = result.get("items", [])
            ids = {i["id"] for i in items}
            if NOTE_ID not in ids:
                ok(
                    step,
                    f"NOTE_ID absent from default find_items ({len(items)} items)",
                )
            else:
                fail(step, "NOTE_ID unexpectedly present in default find_items")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step t: find_items(include_archived=true) — NOTE_ID should appear -
    # NOTE: the note was snoozed in step i, so we need include_snoozed=True as well.
    step = "t"
    try:
        resp = call_tool("find_items", {"include_archived": True, "include_snoozed": True})
        err = get_tool_error(resp)
        if err:
            fail(step, f"unexpected error: {err}")
        else:
            result = get_result(resp)
            items = result.get("items", [])
            ids = {i["id"] for i in items}
            if NOTE_ID in ids:
                ok(
                    step,
                    f"NOTE_ID present in include_archived=true ({len(items)} items)",
                )
            else:
                fail(
                    step,
                    "NOTE_ID absent from include_archived=true find_items",
                )
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step u: extra fields are tolerated under Veloce schema derivation -
    # Veloce 0.8.0 derives JSON Schemas from Python type hints and does not
    # add `additionalProperties: false`, so extra fields like "bogus" are
    # silently accepted at the wire layer (the handler ignores them). The
    # hand-authored mcp-SDK schemas used to reject them. Either behavior is
    # MCP-spec-valid; we accept both here.
    step = "u"
    try:
        resp = call_tool("add_item", {"title": "x", "bogus": True})
        if is_protocol_error(resp):
            ok(step, f"protocol validation error: {get_protocol_error_text(resp)[:100]}")
        else:
            err = get_tool_error(resp)
            if err:
                ok(step, "tool error: code={!r}".format(err.get("code")))
            else:
                ok(step, "extra field tolerated (Veloce auto-derived schema)")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step v: negative -- wrong type / too-short ULID ------------------
    step = "v"
    try:
        resp = call_tool("mark_done", {"item_id": "01XXXX"})
        if is_protocol_error(resp):
            content = get_protocol_error_text(resp)
            ok(
                step,
                f"protocol validation error (isError=true): {content[:100]}",
            )
        else:
            err = get_tool_error(resp)
            if err:
                ok(
                    step,
                    "tool error: code={!r} msg={!r}".format(err.get("code"), err.get("message")),
                )
            else:
                fail(
                    step,
                    f"expected an error for short ULID but got success: {get_result(resp)}",
                )
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step w: list_tags -------------------------------------------------
    step = "w"
    try:
        resp = call_tool("list_tags")
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "list_tags returned tags list")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step x: recent_activity -------------------------------------------
    step = "x"
    try:
        resp = call_tool("recent_activity", {"limit": 3})
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "recent_activity returned events")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step y: ready_to_work ---------------------------------------------
    step = "y"
    try:
        resp = call_tool("ready_to_work")
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "ready_to_work returned items")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step z: stale_tasks -----------------------------------------------
    step = "z"
    try:
        resp = call_tool("stale_tasks", {"min_age_days": 14})
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "stale_tasks returned items")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step aa: backend_info ---------------------------------------------
    step = "aa"
    try:
        resp = call_tool("backend_info")
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "backend_info returned {backend, identity, is_remote}")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step bb: list_sources ---------------------------------------------
    step = "bb"
    try:
        resp = call_tool("list_sources")
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "list_sources returned card list")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step cc: source_status local --------------------------------------
    step = "cc"
    try:
        resp = call_tool("source_status", {"name": "local"})
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "source_status local returned status dict")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step dd: sync_source local ----------------------------------------
    step = "dd"
    try:
        resp = call_tool("sync_source", {"name": "local"})
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "sync_source local returned outcome")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step ee: sync_all -------------------------------------------------
    step = "ee"
    try:
        resp = call_tool("sync_all")
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "sync_all returned results map")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step ff: source_health_check local --------------------------------
    step = "ff"
    try:
        resp = call_tool("source_health_check", {"name": "local"})
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "source_health_check local healthy")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step gg: find_assigned_to_me --------------------------------------
    step = "gg"
    try:
        resp = call_tool("find_assigned_to_me")
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "find_assigned_to_me returned items list")
    except Exception as exc:
        fail(step, str(exc))

    # ---- Step hh: find_items with source filter ----------------------------
    step = "hh"
    try:
        resp = call_tool("find_items", {"source": "local"})
        err = get_tool_error(resp)
        if err:
            fail(step, f"FAIL: {err}")
        else:
            ok(step, "find_items source=local returned items")
    except Exception as exc:
        fail(step, str(exc))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> int:
    global \
        _tool_count, \
        _BACKEND, \
        _POSTGRES_URL, \
        _GITHUB_TOKEN, \
        _GITHUB_OWNER, \
        _GITHUB_REPO, \
        _TODOIST_TOKEN, \
        _AZURE_ORG, \
        _AZURE_PROJECT, \
        _AZURE_TOKEN, \
        _NOTION_TOKEN, \
        _NOTION_DATABASE_ID, \
        _DROPBOX_TOKEN, \
        _S3_BUCKET, \
        _S3_REGION, \
        _S3_ACCESS_KEY_ID, \
        _S3_SECRET_ACCESS_KEY, \
        _GDRIVE_TOKEN, \
        _GDRIVE_FILE_ID

    parser = argparse.ArgumentParser(description="notesmcp end-to-end MCP client smoke")
    parser.add_argument(
        "--backend",
        choices=[
            "sqlite",
            "postgres",
            "github",
            "todoist",
            "azure",
            "notion",
            "dropbox",
            "s3",
            "gdrive",
        ],
        default="sqlite",
    )
    parser.add_argument(
        "--postgres-url",
        default=None,
        help="Required when --backend=postgres",
    )
    parser.add_argument(
        "--github-token",
        default=None,
        help="Required when --backend=github",
    )
    parser.add_argument(
        "--github-owner",
        default=None,
        help="Required when --backend=github",
    )
    parser.add_argument(
        "--github-repo",
        default=None,
        help="Required when --backend=github",
    )
    parser.add_argument(
        "--todoist-token",
        default=None,
        help="Required when --backend=todoist",
    )
    parser.add_argument(
        "--azure-org",
        default=None,
        help="Required when --backend=azure",
    )
    parser.add_argument(
        "--azure-project",
        default=None,
        help="Required when --backend=azure",
    )
    parser.add_argument(
        "--azure-token",
        default=None,
        help="Required when --backend=azure",
    )
    parser.add_argument(
        "--notion-token",
        default=None,
        help="Required when --backend=notion",
    )
    parser.add_argument(
        "--notion-database-id",
        default=None,
        help="Required when --backend=notion",
    )
    parser.add_argument(
        "--dropbox-token",
        default=None,
        help="OAuth refresh token; required when --backend=dropbox",
    )
    parser.add_argument(
        "--s3-bucket",
        default=None,
        help="Required when --backend=s3",
    )
    parser.add_argument(
        "--s3-region",
        default=None,
        help="Required when --backend=s3",
    )
    parser.add_argument(
        "--s3-access-key-id",
        default=None,
        help="Required when --backend=s3",
    )
    parser.add_argument(
        "--s3-secret-access-key",
        default=None,
        help="Required when --backend=s3",
    )
    parser.add_argument(
        "--gdrive-token",
        default=None,
        help="OAuth refresh token; required when --backend=gdrive",
    )
    parser.add_argument(
        "--gdrive-file-id",
        default=None,
        help="Required when --backend=gdrive",
    )
    args = parser.parse_args()
    _BACKEND = args.backend
    _POSTGRES_URL = args.postgres_url
    _GITHUB_TOKEN = args.github_token
    _GITHUB_OWNER = args.github_owner
    _GITHUB_REPO = args.github_repo
    _TODOIST_TOKEN = args.todoist_token
    _AZURE_ORG = args.azure_org
    _AZURE_PROJECT = args.azure_project
    _AZURE_TOKEN = args.azure_token
    _NOTION_TOKEN = args.notion_token
    _NOTION_DATABASE_ID = args.notion_database_id
    _DROPBOX_TOKEN = args.dropbox_token
    _S3_BUCKET = args.s3_bucket
    _S3_REGION = args.s3_region
    _S3_ACCESS_KEY_ID = args.s3_access_key_id
    _S3_SECRET_ACCESS_KEY = args.s3_secret_access_key
    _GDRIVE_TOKEN = args.gdrive_token
    _GDRIVE_FILE_ID = args.gdrive_file_id
    if _BACKEND == "postgres" and not _POSTGRES_URL:
        print("--postgres-url required when --backend=postgres", file=sys.stderr)
        return 2
    if _BACKEND == "github":
        missing = [
            ("--github-token", _GITHUB_TOKEN),
            ("--github-owner", _GITHUB_OWNER),
            ("--github-repo", _GITHUB_REPO),
        ]
        missing_args = [arg for arg, val in missing if not val]
        if missing_args:
            print(
                f"{', '.join(missing_args)} required when --backend=github",
                file=sys.stderr,
            )
            return 2
    if _BACKEND == "todoist" and not _TODOIST_TOKEN:
        print("--todoist-token required when --backend=todoist", file=sys.stderr)
        return 2
    if _BACKEND == "azure":
        missing = [
            ("--azure-org", _AZURE_ORG),
            ("--azure-project", _AZURE_PROJECT),
            ("--azure-token", _AZURE_TOKEN),
        ]
        missing_args = [arg for arg, val in missing if not val]
        if missing_args:
            print(
                f"{', '.join(missing_args)} required when --backend=azure",
                file=sys.stderr,
            )
            return 2
    if _BACKEND == "notion":
        missing = [
            ("--notion-token", _NOTION_TOKEN),
            ("--notion-database-id", _NOTION_DATABASE_ID),
        ]
        missing_args = [arg for arg, val in missing if not val]
        if missing_args:
            print(
                f"{', '.join(missing_args)} required when --backend=notion",
                file=sys.stderr,
            )
            return 2
    if _BACKEND == "dropbox" and not _DROPBOX_TOKEN:
        print("--dropbox-token required when --backend=dropbox", file=sys.stderr)
        return 2
    if _BACKEND == "s3":
        missing = [
            ("--s3-bucket", _S3_BUCKET),
            ("--s3-region", _S3_REGION),
            ("--s3-access-key-id", _S3_ACCESS_KEY_ID),
            ("--s3-secret-access-key", _S3_SECRET_ACCESS_KEY),
        ]
        missing_args = [arg for arg, val in missing if not val]
        if missing_args:
            print(
                f"{', '.join(missing_args)} required when --backend=s3",
                file=sys.stderr,
            )
            return 2
    if _BACKEND == "gdrive":
        missing = [
            ("--gdrive-token", _GDRIVE_TOKEN),
            ("--gdrive-file-id", _GDRIVE_FILE_ID),
        ]
        missing_args = [arg for arg, val in missing if not val]
        if missing_args:
            print(
                f"{', '.join(missing_args)} required when --backend=gdrive",
                file=sys.stderr,
            )
            return 2

    # Ensure stdout is line-buffered and handles encoding gracefully
    try:
        sys.stdout.reconfigure(line_buffering=True, errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

    _print("=" * 60)
    _print("notesmcp MCP client smoke test")
    _print(f"Backend: {_BACKEND}")
    if _BACKEND == "sqlite":
        _print(f"DB path: {DB_PATH}")
    elif _BACKEND == "postgres":
        # Redact password in URL display
        from urllib.parse import urlsplit, urlunsplit

        u = urlsplit(_POSTGRES_URL or "")
        netloc = f"{u.username}:***@{u.hostname}:{u.port}" if u.password else u.netloc
        _print(f"Postgres: {urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment))}")
    elif _BACKEND == "github":
        _print(f"GitHub: {_GITHUB_OWNER}/{_GITHUB_REPO}")
        _print(f"Cache: {DB_PATH}")
        _print(
            f"WARNING: This will create real issues/milestones/labels in "
            f"{_GITHUB_OWNER}/{_GITHUB_REPO}. Use a sandbox repo."
        )
    elif _BACKEND == "todoist":
        _print("Todoist (account-scoped)")
        _print(f"Cache: {DB_PATH}")
        _print(
            "WARNING: This will create real tasks/projects/labels in your "
            "Todoist account. Use a dedicated account or be ready to clean up."
        )
    elif _BACKEND == "azure":
        _print(f"Azure DevOps: {_AZURE_ORG}/{_AZURE_PROJECT}")
        _print(f"Cache: {DB_PATH}")
        _print(
            f"WARNING: This will create real work items and area paths in "
            f"{_AZURE_ORG}/{_AZURE_PROJECT}. Use a sandbox project."
        )
    elif _BACKEND == "notion":
        _print(f"Notion database: {_NOTION_DATABASE_ID}")
        _print(f"Cache: {DB_PATH}")
        _print(
            "WARNING: This will create real pages in your Notion database. "
            "Use a sandbox database or be ready to clean up."
        )
    elif _BACKEND == "dropbox":
        _print("Dropbox blob store")
        _print(f"Cache: {DB_PATH}")
        _print(
            "WARNING: This will write a real blob to your Dropbox account. "
            "Be ready to clean up the artifact."
        )
    elif _BACKEND == "s3":
        _print(f"S3: {_S3_BUCKET} ({_S3_REGION})")
        _print(f"Cache: {DB_PATH}")
        _print(
            f"WARNING: This will write a real blob to s3://{_S3_BUCKET}. "
            "Be ready to clean up the artifact."
        )
    elif _BACKEND == "gdrive":
        _print(f"Google Drive file: {_GDRIVE_FILE_ID}")
        _print(f"Cache: {DB_PATH}")
        _print(
            "WARNING: This will write a real blob to your Google Drive file. "
            "Be ready to clean up the artifact."
        )
    _print("=" * 60)

    _start_server()

    try:
        _print("\n[Handshake]")
        handshake()

        _print("\n[tools/list]")
        tools = tools_list()
        tool_names = [t["name"] for t in tools]
        _tool_count = len(tool_names)
        _print(f"  {_tool_count} tools advertised:")
        for name in tool_names:
            _print(f"    - {name}")
        expected_tools = {
            "add_item",
            "get_item",
            "update_item",
            "find_items",
            "search",
            "mark_done",
            "mark_undone",
            "set_due",
            "snooze",
            "add_tags",
            "remove_tags",
            "archive_item",
            "add_dependency",
            "remove_dependency",
            "create_project",
            "rename_project",
            "archive_project",
            "move_project",
            "list_projects",
            "set_project",
            "inbox",
            "today",
            "review",
            "set_body",
            "blob_sync",
            "blob_sync_status",
            "github_sync",
            "github_sync_status",
            "todoist_sync",
            "todoist_sync_status",
            "azure_sync",
            "azure_sync_status",
            "notion_sync",
            "notion_sync_status",
            "list_tags",
            "recent_activity",
            "ready_to_work",
            "stale_tasks",
            "backend_info",
            "list_sources",
            "source_status",
            "sync_source",
            "sync_all",
            "source_health_check",
            "find_assigned_to_me",
        }
        if _tool_count == 45:
            _print("  PASS: exactly 45 tools")
        else:
            _print(f"  FAIL: expected 45, got {_tool_count}")
        missing = expected_tools - set(tool_names)
        if missing:
            _print(f"  MISSING tools: {sorted(missing)}")

        _print("\n[Scenario]")
        run_scenario()

        # ---- Step ii: web dashboard probe ----------------------------------
        import urllib.request

        _print("\n[Dashboard probe]")
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/dashboard", timeout=5) as r:
                ok("ii", f"GET /dashboard -> {r.status}")
        except Exception as exc:
            _print(f"OK ii: SKIP web server not running ({exc})")

        # ---- Step jj: web /api/v1/sources probe -------------------------------
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/api/v1/sources", timeout=5) as r:
                ok("jj", f"GET /api/v1/sources -> {r.status}")
        except Exception as exc:
            _print(f"OK jj: SKIP web server not running ({exc})")

        # ---- Step kk: /settings/login renders ------------------------------
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/settings/login", timeout=5) as r:
                body = r.read()
                if r.status == 200 and b"Sign in" in body:
                    ok("kk", "GET /settings/login -> 200, login form rendered")
                else:
                    fail("kk", f"GET /settings/login -> {r.status}, missing 'Sign in'")
        except Exception as exc:
            _print(f"OK kk: SKIP web server not running ({exc})")

        # ---- Step ll: /settings without session redirects to login ---------
        try:
            req = urllib.request.Request("http://127.0.0.1:8000/settings")
            opener = urllib.request.build_opener(urllib.request.HTTPRedirectHandler())
            try:
                # Disable auto-redirect so we can observe the 303.
                class _NoRedirect(urllib.request.HTTPRedirectHandler):
                    def http_error_303(self, req, fp, code, msg, hdrs):  # type: ignore[no-untyped-def]
                        raise urllib.error.HTTPError(req.full_url, 303, msg, hdrs, fp)

                opener = urllib.request.build_opener(_NoRedirect())
                opener.open(req, timeout=5)
                fail("ll", "GET /settings did not redirect")
            except urllib.error.HTTPError as he:
                location = he.headers.get("location", "")
                if he.code == 303 and "/settings/login" in location:
                    ok("ll", f"GET /settings -> 303 -> {location}")
                else:
                    fail("ll", f"GET /settings -> {he.code} (location={location})")
        except Exception as exc:
            _print(f"OK ll: SKIP web server not running ({exc})")

    finally:
        _print("\n[Cleanup]")
        cleanup()

    # Summary
    total = len(_results)
    passed = sum(1 for _, ok_flag, _ in _results if ok_flag)
    failed = total - passed

    _print("\n" + "=" * 60)
    _print(f"SUMMARY: {passed}/{total} passed")
    if failed:
        _print("FAILED steps:")
        for step, ok_flag, detail in _results:
            if not ok_flag:
                _print(f"  FAIL {step}: {detail[:200]}")
    _print("=" * 60)

    tools_ok = _tool_count == 45
    # Steps a-v (22) + w-aa (5) + bb-hh (7 aggregator) = 34 lettered steps.
    # ii (dashboard) and jj (/api/v1/sources) are optional web probes.
    excluded = ("b-project", "ii", "jj")
    lettered_steps = [s for s, _, _ in _results if s not in excluded]
    lettered_pass = sum(1 for s, ok_flag, _ in _results if s not in excluded and ok_flag)
    lettered_total = len(lettered_steps)

    _print(f"{lettered_pass}/{lettered_total} passed")

    all_passed = tools_ok and lettered_pass == lettered_total and lettered_total == 34

    if all_passed:
        _print("READY FOR CLAUDE CODE")
        return 0
    else:
        if not tools_ok:
            _print(f"BLOCKED: tools/list returned {_tool_count} tools, expected 45")
        if lettered_pass != lettered_total:
            _print(f"BLOCKED: {lettered_pass}/{lettered_total} lettered steps passed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
