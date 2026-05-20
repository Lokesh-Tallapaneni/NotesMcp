"""AzureDevOpsAdapter conformance against the shared StorageAdapter contract."""

from __future__ import annotations

import itertools
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest_asyncio
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from tests.adapters._conformance import ConformanceTests

_BASE = "https://dev.azure.com/myorg/myproj/_apis"

_DEFAULTS = {
    "System.Title": "",
    "System.Description": "",
    "System.State": "To Do",
    "System.CreatedDate": "2026-05-17T12:00:00Z",
    "System.ChangedDate": "2026-05-17T12:00:00Z",
}


def _fields_from_ops(ops: list[dict], base: dict) -> dict:
    fields = dict(base)
    for op in ops:
        p = op.get("path", "")
        if p.startswith("/fields/"):
            fields[p[len("/fields/") :]] = op["value"]
    return fields


def _install(mock: respx.MockRouter) -> None:
    wi_ids = itertools.count(1)
    node_ids = itertools.count(1)
    workitems: dict[int, dict] = {}

    mock.get("/wit/fields", name="fields").mock(
        return_value=httpx.Response(200, json={"value": []})
    )
    mock.get("/wit/workitemtypes/Task/states", name="states").mock(
        return_value=httpx.Response(
            200,
            json={
                "count": 3,
                "value": [
                    {"name": "To Do", "category": "Proposed"},
                    {"name": "Doing", "category": "InProgress"},
                    {"name": "Done", "category": "Completed"},
                ],
            },
        )
    )
    mock.get("/wit/classificationnodes/areas", name="areas").mock(
        return_value=httpx.Response(
            200, json={"id": 999, "name": "myproj", "children": []}
        )
    )
    mock.post("/wit/wiql", name="wiql").mock(
        return_value=httpx.Response(200, json={"workItems": []})
    )
    mock.get(url__regex=r".*/wit/workitems$", name="batch").mock(
        return_value=httpx.Response(200, json={"value": []})
    )

    def create_wi(request: httpx.Request) -> httpx.Response:
        ops = json.loads(request.content)
        n = next(wi_ids)
        fields = _fields_from_ops(ops, _DEFAULTS)
        workitems[n] = {"id": n, "fields": fields}
        return httpx.Response(200, json=workitems[n])

    def patch_wi(request: httpx.Request) -> httpx.Response:
        ops = json.loads(request.content)
        wid = int(request.url.path.rstrip("/").rsplit("/", 1)[-1])
        wi = workitems.setdefault(wid, {"id": wid, "fields": dict(_DEFAULTS)})
        wi["fields"] = _fields_from_ops(ops, wi["fields"])
        return httpx.Response(200, json=wi)

    def create_area(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        n = next(node_ids)
        return httpx.Response(
            200, json={"id": n, "name": body.get("name", ""), "path": ""}
        )

    def patch_area(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200, json={"id": 1, "name": body.get("name", ""), "path": ""}
        )

    # Register specific routes before catch-all regexes.
    # Regex matches against full URL; use [^?]* to stop before query string.
    mock.post(
        url__regex=r".*/wit/workitems/\$Task[^?]*", name="create_wi"
    ).mock(side_effect=create_wi)
    mock.patch(
        url__regex=r".*/wit/workitems/\d+[^?]*", name="patch_wi"
    ).mock(side_effect=patch_wi)
    mock.post(
        url__regex=r".*/wit/classificationnodes/areas", name="create_area"
    ).mock(side_effect=create_area)
    mock.patch(
        url__regex=r".*/wit/classificationnodes/areas", name="patch_area"
    ).mock(side_effect=patch_area)


class TestAzureConformance(ConformanceTests):
    @pytest_asyncio.fixture
    async def adapter(self, tmp_path: Path) -> AsyncIterator[AzureDevOpsAdapter]:
        with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
            _install(mock)
            ad = AzureDevOpsAdapter(
                org="myorg",
                project="myproj",
                token="pat",
                cache_path=tmp_path / "az.db",
            )
            await ad.open()
            try:
                yield ad
            finally:
                await ad.close()
