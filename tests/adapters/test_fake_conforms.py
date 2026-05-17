from collections.abc import AsyncIterator

import pytest_asyncio

from tests.adapters._conformance import ConformanceTests
from tests.core.fake_adapter import FakeAdapter


class TestFakeConformance(ConformanceTests):
    @pytest_asyncio.fixture
    async def adapter(self) -> AsyncIterator[FakeAdapter]:
        a = FakeAdapter()
        await a.open()
        await a.migrate()
        yield a
        await a.close()
