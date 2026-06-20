"""Regression tests for AzureDevOpsAdapter `_load_states` Closed-state preference.

Covers both branches of `_load_states`:
- API returns Completed states with `Resolved` listed before `Closed` — adapter
  must still pick `Closed` rather than first-encountered.
- API returns no Completed states (fallback branch) — adapter must seed
  `_done_state` to `"Closed"`, not leave whatever the constructor set.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter

pytestmark = pytest.mark.asyncio


_RESOLVED_BEFORE_CLOSED = {
    "count": 4,
    "value": [
        {"name": "To Do", "category": "Proposed"},
        {"name": "Doing", "category": "InProgress"},
        {"name": "Resolved", "category": "Completed"},
        {"name": "Closed", "category": "Completed"},
    ],
}

_NO_COMPLETED = {
    "count": 2,
    "value": [
        {"name": "New", "category": "Proposed"},
        {"name": "Active", "category": "InProgress"},
    ],
}


async def test_load_states_prefers_closed_over_first_completed(tmp_path: Path) -> None:
    with respx.mock(base_url="https://dev.azure.com/myorg/myproj/_apis") as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(200, json={"value": []})
        )
        mock.get("/wit/workitemtypes/Task/states", name="states").mock(
            return_value=httpx.Response(200, json=_RESOLVED_BEFORE_CLOSED)
        )
        ad = AzureDevOpsAdapter(
            org="myorg", project="myproj", token="pat", cache_path=tmp_path / "az.db"
        )
        await ad.open()
        try:
            assert ad._done_states == {"Resolved", "Closed"}
            assert ad._done_state == "Closed"
        finally:
            await ad.close()


async def test_load_states_fallback_seeds_closed_as_default(tmp_path: Path) -> None:
    with respx.mock(base_url="https://dev.azure.com/myorg/myproj/_apis") as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(200, json={"value": []})
        )
        mock.get("/wit/workitemtypes/Task/states", name="states").mock(
            return_value=httpx.Response(200, json=_NO_COMPLETED)
        )
        ad = AzureDevOpsAdapter(
            org="myorg", project="myproj", token="pat", cache_path=tmp_path / "az.db"
        )
        await ad.open()
        try:
            assert ad._done_states == {"Closed", "Done", "Resolved", "Completed"}
            assert ad._done_state == "Closed"
        finally:
            await ad.close()
