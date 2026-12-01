"""Browser tests run their server on the Proactor loop on Windows.

The project-wide Selector policy exists for psycopg; no e2e test uses it. On the Selector loop the
live server shared with a Playwright thread intermittently left a closed socket registered, and
``select()`` failed with WinError 10038 in the middle of a test.
"""

from __future__ import annotations

import asyncio
import sys

import pytest

if sys.platform == "win32":

    @pytest.fixture(scope="session")
    def event_loop_policy() -> asyncio.AbstractEventLoopPolicy:
        return asyncio.WindowsProactorEventLoopPolicy()
