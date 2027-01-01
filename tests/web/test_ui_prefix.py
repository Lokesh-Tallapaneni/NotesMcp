"""Page read models answer under /api/ui only, are not MCP tools, and refuse unknown filters."""

from __future__ import annotations

import ast
import inspect

import pytest
from veloce import TestClient

from notesmcp.web.api import API_PREFIX, DOMAINS, UI_PREFIX
from tests.web.conftest import client  # noqa: F401

PAGE_MODELS = [
    "/today/view",
    "/today/close",
    "/tasks/view",
    "/tasks/statuses?ids=a",
    "/nav/counts",
    "/nav/about",
    "/palette?q=a",
    "/tree",
    "/record-types/overview",
]


@pytest.mark.parametrize("path", PAGE_MODELS)
def test_a_page_model_answers_under_the_ui_prefix_only(
    client: TestClient,  # noqa: F811
    path: str,
) -> None:
    assert client.get(UI_PREFIX + path).status_code == 200
    # 405 where the old path now matches another route's template (record-types/{name}).
    assert client.get(API_PREFIX + path).status_code in {404, 405}


def test_the_item_and_project_views_moved_too(client: TestClient) -> None:  # noqa: F811
    item = client.post(f"{API_PREFIX}/items", json={"title": "a"}).json()["id"]
    project = client.post(f"{API_PREFIX}/projects", json={"name": "P"}).json()["id"]
    assert client.get(f"{UI_PREFIX}/items/{item}/view").status_code == 200
    assert client.get(f"{UI_PREFIX}/projects/{project}/view").status_code == 200
    assert client.get(f"{API_PREFIX}/items/{item}/view").status_code == 404
    assert client.get(f"{API_PREFIX}/projects/{project}/view").status_code == 404


def test_a_misspelt_filter_on_a_page_model_is_refused(client: TestClient) -> None:  # noqa: F811
    response = client.get(f"{UI_PREFIX}/tasks/view?stauts=open")
    assert response.status_code == 422 and response.json()["code"] == "validation"


def test_no_page_model_is_an_mcp_tool() -> None:
    offenders = []
    for module in DOMAINS:
        ui_names = {
            name
            for name, value in vars(module).items()
            if any(value is r for r in getattr(module, "ui_routers", ()))
        }
        for node in ast.walk(ast.parse(inspect.getsource(module))):
            if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
                continue
            for deco in node.decorator_list:
                if (
                    isinstance(deco, ast.Call)
                    and isinstance(deco.func, ast.Attribute)
                    and isinstance(deco.func.value, ast.Name)
                    and deco.func.value.id in ui_names
                    and any(k.arg == "expose_as_mcp_tool" for k in deco.keywords)
                ):
                    offenders.append(f"{module.__name__}.{node.name}")
    assert offenders == []
