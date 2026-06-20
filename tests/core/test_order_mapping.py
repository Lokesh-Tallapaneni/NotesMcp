"""Completeness and immutability checks for the centralized order mappings."""

import typing
from types import MappingProxyType

import pytest

from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Order, OrderBy


def test_every_OrderBy_literal_value_has_ORDER_BY_COLUMN_entry() -> None:
    for value in typing.get_args(OrderBy):
        assert value in ORDER_BY_COLUMN, f"OrderBy literal '{value}' missing from ORDER_BY_COLUMN"


def test_every_Order_literal_value_has_ORDER_DIRECTION_entry() -> None:
    for value in typing.get_args(Order):
        assert value in ORDER_DIRECTION, f"Order literal '{value}' missing from ORDER_DIRECTION"


def test_ORDER_BY_COLUMN_is_immutable() -> None:
    assert isinstance(ORDER_BY_COLUMN, MappingProxyType)
    with pytest.raises(TypeError):
        ORDER_BY_COLUMN["x"] = "y"  # type: ignore[index]


def test_ORDER_DIRECTION_is_immutable() -> None:
    assert isinstance(ORDER_DIRECTION, MappingProxyType)
    with pytest.raises(TypeError):
        ORDER_DIRECTION["x"] = "y"  # type: ignore[index]


def test_ORDER_DIRECTION_values_are_sql_keywords() -> None:
    assert ORDER_DIRECTION["asc"] == "ASC"
    assert ORDER_DIRECTION["desc"] == "DESC"
