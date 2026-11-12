"""remote_attachments: files a synced item already carries in its stored payload."""

from __future__ import annotations

from notesmcp.sources._remote_attachments import MAX_ATTACHMENTS, remote_attachments

GUID = "0b8c3d52-6f1e-4a47-9f0a-2b7c1d9e8f10"


def _azure(*relations: dict) -> dict:
    return {"id": 1, "relations": list(relations)}


def test_an_azure_attached_file_becomes_a_proxied_link_with_name_and_size() -> None:
    payload = _azure(
        {
            "rel": "AttachedFile",
            "url": f"https://dev.azure.com/o/p/_apis/wit/attachments/{GUID}?fileName=flow.png",
            "attributes": {"name": "wallet-flow-v3.png", "resourceSize": 860160},
        }
    )
    [one] = remote_attachments("azure", payload)
    assert one == {
        "name": "wallet-flow-v3.png",
        "size": 860160,
        "href": f"/api/v1/sources/azure/attachment/{GUID}",
        "from": "azure",
    }


def test_the_name_falls_back_to_the_url_file_name() -> None:
    payload = _azure(
        {
            "rel": "AttachedFile",
            "url": f"https://x/_apis/wit/attachments/{GUID}?fileName=spec%20v2.pdf",
        }
    )
    assert remote_attachments("azure", payload)[0]["name"] == "spec v2.pdf"


def test_other_azure_relations_are_not_attachments() -> None:
    payload = _azure(
        {"rel": "System.LinkTypes.Hierarchy-Reverse", "url": "https://x/_apis/wit/workItems/5"},
        {"rel": "Hyperlink", "url": "https://example.test/page"},
    )
    assert remote_attachments("azure", payload) == []


def test_an_azure_attachment_without_a_guid_is_ignored() -> None:
    payload = _azure({"rel": "AttachedFile", "url": "https://x/_apis/wit/attachments/not-a-guid"})
    assert remote_attachments("azure", payload) == []


def test_a_hostile_azure_url_never_leaks_into_the_link() -> None:
    payload = _azure(
        {
            "rel": "AttachedFile",
            "url": f"https://evil.test/{GUID}/../../x",
            "attributes": {"name": "a"},
        }
    )
    [one] = remote_attachments("azure", payload)
    assert one["href"] == f"/api/v1/sources/azure/attachment/{GUID}" and "evil" not in one["href"]


def test_notion_file_properties_list_their_https_urls() -> None:
    payload = {
        "properties": {
            "Files": {
                "type": "files",
                "files": [
                    {
                        "name": "brief.pdf",
                        "type": "file",
                        "file": {"url": "https://s3.test/brief.pdf"},
                    },
                    {
                        "name": "ext.png",
                        "type": "external",
                        "external": {"url": "https://cdn.test/e.png"},
                    },
                    {"name": "bad", "type": "external", "external": {"url": "javascript:alert(1)"}},
                ],
            },
            "Title": {"type": "title", "title": []},
        }
    }
    assert [a["name"] for a in remote_attachments("notion", payload)] == ["brief.pdf", "ext.png"]


def test_sources_without_attachment_data_have_none() -> None:
    for source in ("github", "todoist", "local", "unknown"):
        assert remote_attachments(source, {"relations": [{"rel": "AttachedFile"}]}) == []


def test_malformed_payloads_do_not_raise() -> None:
    assert remote_attachments("azure", {"relations": "nope"}) == []
    assert remote_attachments("azure", {"relations": [None, 3, "x"]}) == []
    assert remote_attachments("notion", {"properties": [1, 2]}) == []


def test_the_list_is_capped() -> None:
    many = _azure(
        *[
            {"rel": "AttachedFile", "url": f"https://x/_apis/wit/attachments/{GUID[:-2]}{i:02d}"}
            for i in range(MAX_ATTACHMENTS + 10)
        ]
    )
    assert len(remote_attachments("azure", many)) == MAX_ATTACHMENTS
