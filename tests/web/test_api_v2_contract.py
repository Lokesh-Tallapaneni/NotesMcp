"""API v2 phase A: one error shape, 201/204, ETag + If-Match, and idempotent creates.

Before: an unknown route answered ``{"detail", "status_code"}``, creates answered 200 with no
``Location``, deletes answered ``200 {ok}``, only items honoured a version, and a retried
duplicate, upload, saved view, update or message made a second copy.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.services import record_types
from notesmcp.web.app import create_app
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32).decode()


@pytest.fixture
def client() -> Iterator[TestClient]:
    svc = asyncio.run(_build_aggregator())
    yield TestClient(create_app(service=svc))
    asyncio.run(svc.cache.close())


def _svc(client: TestClient) -> Any:
    return client.app.state.service


def _project(client: TestClient, name: str = "Jobs") -> dict[str, Any]:
    made = client.post(f"{API}/projects/manage", json={"action": "create", "name": name}, headers=H)
    assert made.status_code == 201, made.text
    return dict(made.json())


def _item(client: TestClient, title: str = "Pay rent") -> dict[str, Any]:
    made = client.post(f"{API}/items", json={"title": title}, headers=H)
    assert made.status_code == 201, made.text
    return dict(made.json())


def _assert_error(body: dict[str, Any], code: str) -> None:
    assert set(body) == {"code", "message", "details"}, body
    assert body["code"] == code and isinstance(body["details"], dict), body


# --- R1: one error shape -------------------------------------------------------------------------


def test_an_unknown_route_answers_the_error_shape(client: TestClient) -> None:
    response = client.get(f"{API}/no-such-route", headers=H)
    assert response.status_code == 404
    _assert_error(response.json(), "route_not_found")


def test_a_wrong_method_answers_the_error_shape(client: TestClient) -> None:
    response = client.put(f"{API}/items", json={}, headers=H)
    assert response.status_code == 405
    _assert_error(response.json(), "method_not_allowed")


def test_a_wrong_json_type_names_the_field_in_details(client: TestClient) -> None:
    response = client.post(f"{API}/items", json={"title": 5}, headers=H)
    assert response.status_code == 422
    assert response.json()["details"]["field"] == "title"


def test_an_unreadable_date_is_a_422_not_a_200(client: TestClient) -> None:
    response = client.get(f"{API}/dates/parse", params={"text": "zzz qqq"}, headers=H)
    assert response.status_code == 422
    assert response.json()["details"]["field"] == "text"


# --- R2: 201 with Location, 204 on delete -------------------------------------------------------


def test_creating_an_item_answers_201_with_its_location(client: TestClient) -> None:
    response = client.post(f"{API}/items", json={"title": "Pay rent"}, headers=H)
    assert response.status_code == 201
    assert response.headers["location"] == f"{API}/items/{response.json()['id']}"
    assert client.get(response.headers["location"], headers=H).status_code == 200


def test_duplicating_an_item_answers_201(client: TestClient) -> None:
    item = _item(client)
    response = client.post(f"{API}/items/{item['id']}/duplicate", json={}, headers=H)
    assert response.status_code == 201
    assert response.headers["location"] == f"{API}/items/{response.json()['id']}"


def test_creating_a_project_answers_201(client: TestClient) -> None:
    made = client.post(f"{API}/projects/manage", json={"action": "create", "name": "A"}, headers=H)
    assert made.status_code == 201
    assert made.headers["location"] == f"{API}/projects/{made.json()['id']}"


def test_renaming_a_project_still_answers_200(client: TestClient) -> None:
    project = _project(client)
    body = {"action": "rename", "project_id": project["id"], "name": "Hunt"}
    assert client.post(f"{API}/projects/manage", json=body, headers=H).status_code == 200


def test_uploading_an_attachment_answers_201_with_its_file_url(client: TestClient) -> None:
    item = _item(client)
    body = {"file_name": "a.png", "content_base64": PNG}
    response = client.post(f"{API}/items/{item['id']}/attachments", json=body, headers=H)
    assert response.status_code == 201
    assert response.headers["location"] == f"{API}/attachments/{response.json()['id']}/file"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/saved-views", {"name": "Mine", "state": {}}),
        ("/agents/send", {"to_prefix": "nobody", "body": "hi"}),
    ],
)
def test_other_creates_answer_201_or_their_refusal(
    client: TestClient, path: str, body: dict[str, Any]
) -> None:
    response = client.post(f"{API}{path}", json=body, headers=H)
    assert response.status_code in {201, 404}, response.text


def test_deleting_a_saved_view_answers_204_with_no_body(client: TestClient) -> None:
    made = client.post(f"{API}/saved-views", json={"name": "Mine", "state": {}}, headers=H)
    response = client.delete(f"{API}/saved-views/{made.json()['id']}", headers=H)
    assert response.status_code == 204 and response.content == b""


def test_deleting_an_attachment_answers_204(client: TestClient) -> None:
    item = _item(client)
    body = {"file_name": "a.png", "content_base64": PNG}
    made = client.post(f"{API}/items/{item['id']}/attachments", json=body, headers=H).json()
    response = client.delete(f"{API}/attachments/{made['id']}", headers=H)
    assert response.status_code == 204 and response.content == b""


# --- R8: ETag, If-Match, expected_updated_at ----------------------------------------------------


def test_a_project_read_carries_its_etag(client: TestClient) -> None:
    project = _project(client)
    response = client.get(f"{API}/projects/{project['id']}", headers=H)
    assert response.headers["etag"] == f'"{response.json()["updated_at"]}"'


def test_a_stale_project_rename_is_refused_with_409(client: TestClient) -> None:
    project = _project(client)
    first = {"action": "rename", "project_id": project["id"], "name": "One"}
    assert client.post(f"{API}/projects/manage", json=first, headers=H).status_code == 200
    stale = {**first, "name": "Two", "expected_updated_at": project["updated_at"]}
    response = client.post(f"{API}/projects/manage", json=stale, headers=H)
    assert response.status_code == 409
    assert response.json()["code"] == "stale_write"
    assert response.json()["details"]["project_id"] == project["id"]
    assert client.get(f"{API}/projects/{project['id']}", headers=H).json()["name"] == "One"


def test_a_project_if_match_mismatch_is_a_412(client: TestClient) -> None:
    project = _project(client)
    body = {"action": "move", "project_id": project["id"], "parent_id": ""}
    headers = {**H, "If-Match": '"2000-01-01T00:00:00+00:00"'}
    response = client.post(f"{API}/projects/manage", json=body, headers=headers)
    assert response.status_code == 412
    assert response.json()["code"] == "precondition_failed"


def test_a_project_if_match_that_matches_lets_the_write_through(client: TestClient) -> None:
    project = _project(client)
    tag = client.get(f"{API}/projects/{project['id']}", headers=H).headers["etag"]
    body = {"action": "rename", "project_id": project["id"], "name": "Fresh"}
    response = client.post(f"{API}/projects/manage", json=body, headers={**H, "If-Match": tag})
    assert response.status_code == 200 and response.json()["name"] == "Fresh"


def test_a_stale_project_archive_keeps_the_project(client: TestClient) -> None:
    project = _project(client)
    rename = {"action": "rename", "project_id": project["id"], "name": "Moved on"}
    client.post(f"{API}/projects/manage", json=rename, headers=H)
    body = {
        "action": "archive",
        "project_id": project["id"],
        "expected_updated_at": project["updated_at"],
    }
    assert client.post(f"{API}/projects/manage", json=body, headers=H).status_code == 409
    assert client.get(f"{API}/projects/{project['id']}", headers=H).json()["archived"] is False


def _company(client: TestClient) -> tuple[str, dict[str, Any]]:
    project = _project(client)["id"]
    asyncio.run(
        record_types.define_type(_svc(client), project, job_types()["Company"], author="test")
    )
    body = {"project_id": project, "type_name": "Company", "values": {"name": "Acme"}}
    made = client.post(f"{API}/records", json=body, headers=H)
    assert made.status_code == 201, made.text
    assert made.headers["location"] == f"{API}/records/{made.json()['record']['id']}"
    return project, dict(made.json()["record"])


def test_a_stale_record_write_is_refused_with_409(client: TestClient) -> None:
    project, record = _company(client)
    base = {"project_id": project, "type_name": "Company", "record_id": record["id"]}
    fresh = client.post(f"{API}/records", json={**base, "values": {"name": "Acme 2"}}, headers=H)
    assert fresh.status_code == 200, fresh.text
    stale = {**base, "values": {"name": "Acme 3"}, "expected_updated_at": record["updated_at"]}
    response = client.post(f"{API}/records", json=stale, headers=H)
    assert response.status_code == 409
    assert response.json()["details"]["record_id"] == record["id"]


def test_a_record_page_etag_guards_the_next_write(client: TestClient) -> None:
    project, record = _company(client)
    tag = client.get(f"{API}/records/{record['id']}", headers=H).headers["etag"]
    body = {
        "project_id": project,
        "type_name": "Company",
        "record_id": record["id"],
        "values": {"name": "Acme 2"},
    }
    assert (
        client.post(f"{API}/records", json=body, headers={**H, "If-Match": tag}).status_code == 200
    )
    again = client.post(f"{API}/records", json=body, headers={**H, "If-Match": tag})
    assert again.status_code == 412


def test_expected_updated_at_on_a_new_record_is_refused(client: TestClient) -> None:
    project, _ = _company(client)
    body = {
        "project_id": project,
        "type_name": "Company",
        "values": {"name": "Other"},
        "expected_updated_at": "2026-01-01T00:00:00+00:00",
    }
    response = client.post(f"{API}/records", json=body, headers=H)
    assert response.status_code == 422
    assert response.json()["details"]["field"] == "expected_updated_at"


# --- R8: idempotent creates ---------------------------------------------------------------------


def test_a_retried_duplicate_makes_one_copy(client: TestClient) -> None:
    item = _item(client)
    body = {"idempotency_key": "dup-1"}
    first = client.post(f"{API}/items/{item['id']}/duplicate", json=body, headers=H)
    second = client.post(f"{API}/items/{item['id']}/duplicate", json=body, headers=H)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


def test_the_idempotency_key_header_works_like_the_body_field(client: TestClient) -> None:
    headers = {**H, "Idempotency-Key": "view-1"}
    first = client.post(f"{API}/saved-views", json={"name": "A", "state": {}}, headers=headers)
    second = client.post(f"{API}/saved-views", json={"name": "A", "state": {}}, headers=headers)
    assert first.json()["id"] == second.json()["id"]
    assert len(client.get(f"{API}/saved-views", headers=H).json()["views"]) == 1


def test_a_header_and_body_key_that_differ_are_refused(client: TestClient) -> None:
    body = {"name": "A", "state": {}, "idempotency_key": "one"}
    headers = {**H, "Idempotency-Key": "two"}
    response = client.post(f"{API}/saved-views", json=body, headers=headers)
    assert response.status_code == 422
    assert response.json()["details"]["field"] == "idempotency_key"


def test_a_key_reused_for_another_request_is_a_409(client: TestClient) -> None:
    client.post(
        f"{API}/saved-views", json={"name": "A", "state": {}, "idempotency_key": "k"}, headers=H
    )
    other = {"name": "B", "state": {}, "idempotency_key": "k"}
    assert client.post(f"{API}/saved-views", json=other, headers=H).status_code == 409


def test_a_retried_upload_stores_one_file(client: TestClient) -> None:
    item = _item(client)
    body = {"file_name": "a.png", "content_base64": PNG, "idempotency_key": "up-1"}
    url = f"{API}/items/{item['id']}/attachments"
    first = client.post(url, json=body, headers=H).json()
    second = client.post(url, json=body, headers=H).json()
    assert first["id"] == second["id"]
    assert len(client.get(url, headers=H).json()["attachments"]) == 1


def test_a_retried_project_update_posts_once(client: TestClient) -> None:
    project = _project(client)
    url = f"{API}/projects/{project['id']}/updates"
    body = {"body": "On track", "idempotency_key": "upd-1"}
    assert (
        client.post(url, json=body, headers=H).json()
        == client.post(url, json=body, headers=H).json()
    )
    assert len(client.get(url, headers=H).json()["updates"]) == 1


def test_a_retried_agent_message_is_sent_once(client: TestClient) -> None:
    register = f"{API}/agents/register"
    client.post(register, json={"display_name": "me"}, headers=H)
    peer = asyncio.run(_mint_agent(client))
    body = {"to_prefix": peer, "body": "hello", "idempotency_key": "msg-1"}
    first = client.post(f"{API}/agents/send", json=body, headers=H)
    second = client.post(f"{API}/agents/send", json=body, headers=H)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


async def _mint_agent(client: TestClient) -> str:
    from notesmcp.agents import messaging
    from notesmcp.security import api_keys as ak

    cache = _svc(client).cache
    key = await ak.mint(cache, label="peer", scope="write")
    await messaging.register(cache, prefix=key.prefix, display_name="peer")
    return str(key.prefix)
