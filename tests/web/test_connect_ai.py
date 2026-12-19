"""C3 (design C03): the Connect an AI tool wizard returns a ready setup with a fresh key."""

from __future__ import annotations

import json

import pytest
from veloce import TestClient

from notesmcp.services import connect

API = "/api/v1/settings/connect-ai"
URL = "https://notes.example.com"


def test_s01_the_claude_code_command_has_the_url_and_the_header() -> None:
    text = connect.snippet(connect.client_for("claude-code"), URL + "/", "nmcp_abc.secret")  # type: ignore[arg-type]
    assert text == (
        "claude mcp add --transport http notesmcp https://notes.example.com/mcp "
        '--header "Authorization: Bearer nmcp_abc.secret"'
    )


def test_s01_claude_desktop_goes_through_mcp_remote() -> None:
    data = json.loads(connect.snippet(connect.client_for("claude-desktop"), URL, "k"))  # type: ignore[arg-type]
    server = data["mcpServers"]["notesmcp"]
    assert server["command"] == "npx"
    assert server["args"] == [
        "-y",
        "mcp-remote",
        f"{URL}/mcp",
        "--header",
        "Authorization: Bearer k",
    ]


@pytest.mark.parametrize("client", ["cursor", "other"])
def test_s01_cursor_and_generic_clients_get_a_url_and_header_block(client: str) -> None:
    data = json.loads(connect.snippet(connect.client_for(client), URL, "k"))  # type: ignore[arg-type]
    assert data == {
        "mcpServers": {"notesmcp": {"url": f"{URL}/mcp", "headers": {"Authorization": "Bearer k"}}}
    }


def test_a_stdio_client_on_this_computer_runs_the_bridge_with_no_key() -> None:
    data = json.loads(connect.snippet(connect.client_for("stdio"), "http://127.0.0.1:8765", None))  # type: ignore[arg-type]
    server = data["mcpServers"]["notesmcp"]
    assert [server["command"], *server["args"]] == connect.bridge_command()
    assert server["args"][-1] == "--mcp-bridge" and "env" not in server


def test_a_stdio_client_elsewhere_gets_the_address_and_the_key_outside_the_arguments() -> None:
    data = json.loads(connect.snippet(connect.client_for("stdio"), URL + "/", "nmcp_abc.secret"))  # type: ignore[arg-type]
    server = data["mcpServers"]["notesmcp"]
    assert server["args"][-3:] == ["--mcp-bridge", "--url", URL]
    assert server["env"] == {"NOTESMCP_BRIDGE_KEY": "nmcp_abc.secret"}


@pytest.mark.parametrize(
    ("frozen", "platform", "appimage", "expected"),
    [
        (True, "win32", None, ["C:/Apps/NotesMCP/current/notesmcp-cli.exe", "--mcp-bridge"]),
        (
            True,
            "linux",
            "/opt/notesmcp/NotesMCP.AppImage",
            ["/opt/notesmcp/NotesMCP.AppImage", "--mcp-bridge"],
        ),
    ],
)
def test_the_packaged_bridge_program(
    monkeypatch: pytest.MonkeyPatch,
    frozen: bool,
    platform: str,
    appimage: str | None,
    expected: list[str],
) -> None:
    monkeypatch.setattr(connect.sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(connect.sys, "platform", platform)
    monkeypatch.setattr(connect.sys, "executable", "C:/Apps/NotesMCP/current/NotesMCP.exe")
    if appimage:
        monkeypatch.setenv("APPIMAGE", appimage)
    got = connect.bridge_command()
    assert [got[0].replace("\\", "/"), *got[1:]] == expected


def test_s01_every_client_has_a_title_a_place_and_a_distinct_id() -> None:
    ids = [c.id for c in connect.CLIENTS]
    assert len(ids) == len(set(ids)) == 5
    assert all(c.title and c.where and c.format in {"shell", "json"} for c in connect.CLIENTS)


def test_s02_the_list_of_clients(authed_client: TestClient) -> None:
    clients = authed_client.get(API).json()["clients"]
    assert [c["id"] for c in clients] == [
        "claude-code",
        "claude-desktop",
        "cursor",
        "stdio",
        "other",
    ]


def test_s03_choosing_a_client_makes_an_agent_key_and_puts_it_in_the_text(
    authed_client: TestClient,
) -> None:
    r = authed_client.post(API, json={"client": "claude-code"})
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Claude Code" and body["format"] == "shell"
    keys = authed_client.get("/api/v1/settings/api-keys").json()["items"]
    (key,) = keys
    assert (key["kind"], key["scope"]) == ("agent", "write") and key["prefix"] == body["key_prefix"]
    assert "Claude Code" in key["label"]
    token = body["text"].split("Bearer ")[1].rstrip('"')
    assert token.startswith("nmcp_" + body["key_prefix"])  # the real token, usable against the API


def test_s03_the_key_in_the_text_really_opens_the_api(authed_client: TestClient) -> None:
    body = authed_client.post(API, json={"client": "cursor"}).json()
    token = json.loads(body["text"])["mcpServers"]["notesmcp"]["headers"]["Authorization"].split()[
        1
    ]
    fresh = TestClient(authed_client.app)
    assert (
        fresh.get("/api/ui/nav/counts", headers={"Authorization": f"Bearer {token}"}).status_code
        == 200
    )


def test_s04_an_unknown_client_is_refused_and_makes_no_key(authed_client: TestClient) -> None:
    r = authed_client.post(API, json={"client": "emacs"})
    assert r.status_code == 422 and "client" in r.text
    assert authed_client.get("/api/v1/settings/api-keys").json()["items"] == []


def test_s05_it_needs_a_session(client: TestClient) -> None:
    assert client.post(API, json={"client": "cursor"}).status_code == 401


@pytest.mark.parametrize("client_id", ["claude-code", "claude-desktop", "cursor", "other"])
def test_a_tool_on_this_computer_needs_no_key(client_id: str) -> None:
    text = connect.snippet(connect.client_for(client_id), "http://127.0.0.1:8765", None)  # type: ignore[arg-type]
    assert "http://127.0.0.1:8765/mcp" in text
    assert "Authorization" not in text and "Bearer" not in text


def test_the_wizard_lists_the_no_key_text_for_this_computer(authed_client: TestClient) -> None:
    clients = authed_client.get(API).json()["clients"]
    code = next(c for c in clients if c["id"] == "claude-code")
    assert (
        code["local_text"] == "claude mcp add --transport http notesmcp http://127.0.0.1:8765/mcp"
    )


def test_apply_directly_makes_a_person_key(authed_client: TestClient) -> None:
    body = authed_client.post(API, json={"client": "cursor", "kind": "person"}).json()
    keys = authed_client.get("/api/v1/settings/api-keys").json()["items"]
    made = next(k for k in keys if k["prefix"] == body["key_prefix"])
    assert made["kind"] == "person" and made["scope"] == "write"
    assert "apply directly" in body["note"]


def test_limits_are_only_for_an_ai_tools_key(authed_client: TestClient) -> None:
    answer = authed_client.post(
        API, json={"client": "cursor", "kind": "person", "action_groups": ["read"]}
    )
    assert answer.status_code == 422 and answer.json()["details"]["field"] == "kind"


def test_s02_the_list_carries_the_action_groups_a_tool_key_may_be_limited_to(
    authed_client: TestClient,
) -> None:
    groups = authed_client.get(API).json()["group_choices"]
    keys = authed_client.get("/api/v1/settings/api-keys").json()["group_choices"]
    assert groups == keys and groups[0]["key"] == "read"
