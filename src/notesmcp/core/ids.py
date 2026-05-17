from typing import NewType

from ulid import ULID

ItemId = NewType("ItemId", str)
ProjectId = NewType("ProjectId", str)
TagId = NewType("TagId", str)


def _new_id() -> str:
    return str(ULID())


def new_item_id() -> ItemId:
    return ItemId(_new_id())


def new_project_id() -> ProjectId:
    return ProjectId(_new_id())


def new_tag_id() -> TagId:
    return TagId(_new_id())
