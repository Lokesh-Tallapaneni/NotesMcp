"""Item attachments: upload, list, serve safely, delete."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.services.attachments import MAX_ATTACHMENT_BYTES
from tests.web.conftest import client  # noqa: F401

HEADERS = {"X-Requested-With": "NotesMCP"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PDF = b"%PDF-1.7\n" + b"\x00" * 16


@pytest.fixture(autouse=True)
def _attachments_in_tmp(client: TestClient, tmp_path: Path) -> Path:  # noqa: F811
    client.app.state.service.settings.attachments_path = tmp_path / "files"
    return tmp_path / "files"


def _item(client: TestClient) -> str:  # noqa: F811
    return str(
        client.post("/api/v1/items", json={"title": "Wallets"}, headers=HEADERS).json()["id"]
    )


def _upload(client: TestClient, item: str, name: str, data: bytes, headers=HEADERS, **kw):  # noqa: F811
    body = {"file_name": name, "content_base64": base64.b64encode(data).decode()}
    return client.post(f"/api/v1/items/{item}/attachments", json=body, headers=headers, **kw)


def test_upload_lists_and_serves_an_image_inline(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    made = _upload(client, item, "flow.png", PNG)
    assert made.status_code == 201
    att = made.json()
    assert (
        att["mime_type"] == "image/png" and att["inline"] is True and att["size_bytes"] == len(PNG)
    )
    listed = client.get(f"/api/v1/items/{item}/attachments", headers=HEADERS).json()["items"]
    assert [a["id"] for a in listed] == [att["id"]]
    served = client.get(att["url"], headers=HEADERS)
    assert served.status_code == 200 and served.body == PNG
    assert served.headers["content-type"].startswith("image/png")
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in served.headers["content-security-policy"]
    assert served.headers["content-disposition"].startswith("inline")


def test_a_pdf_is_served_inline(client: TestClient) -> None:  # noqa: F811
    att = _upload(client, _item(client), "spec.pdf", PDF).json()
    assert att["mime_type"] == "application/pdf" and att["inline"] is True


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("diagram.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'),
        ("page.html", b"<html><script>alert(1)</script></html>"),
        ("notes.txt", b"hello"),
    ],
)
def test_active_or_unknown_content_is_only_ever_a_download(
    client: TestClient,  # noqa: F811
    name: str,
    data: bytes,
) -> None:
    att = _upload(client, _item(client), name, data).json()
    assert att["inline"] is False and att["mime_type"] == "application/octet-stream"
    served = client.get(att["url"], headers=HEADERS)
    assert served.headers["content-type"].startswith("application/octet-stream")
    assert served.headers["content-disposition"].startswith("attachment")


def test_the_client_cannot_choose_the_content_type(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    body = {"file_name": "x.png", "content_base64": base64.b64encode(b"not a png").decode()}
    att = client.post(f"/api/v1/items/{item}/attachments", json=body, headers=HEADERS).json()
    assert att["mime_type"] == "application/octet-stream"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        (r"..\..\windows\win.ini", "win.ini"),
        ("a/b/c.png", "c.png"),
        ("we\x00ird\x1fname.png", "weirdname.png"),
    ],
)
def test_file_names_cannot_reach_the_filesystem(
    client: TestClient,  # noqa: F811
    _attachments_in_tmp: Path,
    raw: str,
    expected: str,
) -> None:
    att = _upload(client, _item(client), raw, PNG).json()
    assert att["file_name"] == expected
    stored = [p.name for p in _attachments_in_tmp.iterdir()]
    assert stored == [att["id"]]
    assert not (_attachments_in_tmp.parent / "passwd").exists()


@pytest.mark.parametrize("name", ["", "   ", "..", ".", "/", "dir/"])
def test_a_blank_file_name_is_rejected(client: TestClient, name: str) -> None:  # noqa: F811
    r = _upload(client, _item(client), name, PNG)
    assert r.status_code == 422 and "file name" in r.text


def test_invalid_base64_and_empty_files_are_rejected(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    bad = client.post(
        f"/api/v1/items/{item}/attachments",
        json={"file_name": "a.png", "content_base64": "***not base64***"},
        headers=HEADERS,
    )
    assert bad.status_code == 422 and "base64" in bad.text
    assert _upload(client, item, "a.png", b"").status_code == 422


def test_the_size_cap_is_enforced_at_the_limit(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    assert _upload(client, item, "ok.bin", b"x" * MAX_ATTACHMENT_BYTES).status_code == 201
    over = _upload(client, item, "big.bin", b"x" * (MAX_ATTACHMENT_BYTES + 1))
    assert over.status_code == 422 and "larger than" in over.text


def test_unknown_item_and_attachment_are_404(client: TestClient) -> None:  # noqa: F811
    assert _upload(client, "01NOSUCHITEM000000000000", "a.png", PNG).status_code == 404
    assert client.get("/api/v1/items/01NOSUCHITEM000000000000/attachments").status_code == 404
    assert client.get("/api/v1/attachments/01NOSUCH/file", headers=HEADERS).status_code == 404
    assert client.delete("/api/v1/attachments/01NOSUCH", headers=HEADERS).status_code == 404


def test_delete_removes_the_row_and_the_stored_file(
    client: TestClient,  # noqa: F811
    _attachments_in_tmp: Path,
) -> None:
    item = _item(client)
    att = _upload(client, item, "a.png", PNG).json()
    assert client.delete(f"/api/v1/attachments/{att['id']}", headers=HEADERS).status_code == 204
    assert client.get(f"/api/v1/items/{item}/attachments").json()["items"] == []
    assert list(_attachments_in_tmp.iterdir()) == []
    assert client.get(att["url"], headers=HEADERS).status_code == 404


def test_a_missing_stored_file_is_a_404_not_a_500(
    client: TestClient,  # noqa: F811
    _attachments_in_tmp: Path,
) -> None:
    att = _upload(client, _item(client), "a.png", PNG).json()
    (_attachments_in_tmp / att["id"]).unlink()
    r = client.get(att["url"], headers=HEADERS)
    assert r.status_code == 404 and "missing" in r.text


def test_a_read_only_key_cannot_upload_or_delete(client: TestClient) -> None:  # noqa: F811
    item = _item(client)
    att = _upload(client, item, "a.png", PNG).json()
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    reader = {**HEADERS, "Authorization": f"Bearer {token}"}
    body = {"file_name": "b.png", "content_base64": base64.b64encode(PNG).decode()}
    assert (
        client.post(f"/api/v1/items/{item}/attachments", json=body, headers=reader).status_code
        == 403
    )
    assert client.delete(f"/api/v1/attachments/{att['id']}", headers=reader).status_code == 403
    assert client.get(f"/api/v1/items/{item}/attachments", headers=reader).status_code == 200


def _fenced_key(client: TestClient, project: str, access: str) -> dict[str, str]:  # noqa: F811
    token = asyncio.run(
        ak.mint(
            client.app.state.service.cache,
            label=f"agent-{access}",
            scope="write",
            projects=[(project, access)],
        )
    ).token
    return {**HEADERS, "Authorization": f"Bearer {token}"}


def _item_in_a_project(client: TestClient) -> tuple[str, str]:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "Shared"}, headers=HEADERS).json()["id"]
    item = client.post(
        "/api/v1/items", json={"title": "Plan", "project_id": project}, headers=HEADERS
    ).json()["id"]
    return str(project), str(item)


def test_a_write_key_that_may_only_read_the_project_cannot_upload_or_delete(
    client: TestClient,  # noqa: F811
    _attachments_in_tmp: Path,
) -> None:
    project, item = _item_in_a_project(client)
    att = _upload(client, item, "a.png", PNG).json()
    reader = _fenced_key(client, project, "read")
    upload = _upload(client, item, "b.png", PNG, headers=reader)
    assert (upload.status_code, upload.json()["code"]) == (403, "insufficient_scope"), upload.json()
    delete = client.delete(f"/api/v1/attachments/{att['id']}", headers=reader)
    assert (delete.status_code, delete.json()["code"]) == (403, "insufficient_scope"), delete.json()
    assert (_attachments_in_tmp / att["id"]).exists()
    listed = client.get(f"/api/v1/items/{item}/attachments", headers=reader).json()["items"]
    assert [a["id"] for a in listed] == [att["id"]]
    assert client.get(att["url"], headers=reader).body == PNG


def test_a_write_key_that_may_write_the_project_uploads_and_deletes(
    client: TestClient,  # noqa: F811
) -> None:
    project, item = _item_in_a_project(client)
    writer = _fenced_key(client, project, "write")
    made = _upload(client, item, "a.png", PNG, headers=writer)
    assert made.status_code == 201, made.json()
    gone = client.delete(f"/api/v1/attachments/{made.json()['id']}", headers=writer)
    assert gone.status_code < 300
