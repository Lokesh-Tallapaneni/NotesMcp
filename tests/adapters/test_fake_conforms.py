import pytest

from tests.adapters._conformance import ConformanceTests
from tests.core.fake_adapter import FakeAdapter


class TestFakeConformance(ConformanceTests):
    @pytest.fixture
    def adapter(self) -> FakeAdapter:
        return FakeAdapter()
