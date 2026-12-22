"""The size limits a person or client can hit, defined once.

Each limit is enforced where its data enters; this module only holds the numbers. They are written
down in ``deploy/operations-safety.md`` and ``tests/test_limits.py`` fails if the two disagree.
"""

from __future__ import annotations

from typing import Final

MAX_TITLE_CHARS: Final[int] = 200
MAX_TAG_CHARS: Final[int] = 100
MAX_ASSIGNEE_CHARS: Final[int] = 100
MAX_BODY_BYTES: Final[int] = 256 * 1024
MAX_PROJECT_UPDATE_CHARS: Final[int] = 2000
MAX_MESSAGE_BYTES: Final[int] = 64 * 1024
MAX_ATTACHMENT_BYTES: Final[int] = 5 * 1024 * 1024
# The largest request body the server reads; a larger one is refused as too_large.
MAX_REQUEST_BYTES: Final[int] = 8 * 1024 * 1024
MAX_REMOTE_IMAGE_BYTES: Final[int] = 5 * 1024 * 1024
MAX_BLOB_BYTES: Final[int] = 25 * 1024 * 1024
MAX_REMOTE_ATTACHMENT_BYTES: Final[int] = 25 * 1024 * 1024
MAX_WEBHOOK_BODY_BYTES: Final[int] = 1024 * 1024
MAX_RECORD_BYTES: Final[int] = 64 * 1024
MAX_FIELDS_PER_TYPE: Final[int] = 60
MAX_FIELD_DEPTH: Final[int] = 10  # object and list fields nested in a record type
MAX_RECORD_TYPES_PER_PROJECT: Final[int] = 50
RECORD_DEFAULT_LIMIT: Final[int] = 25
RECORD_MAX_LIMIT: Final[int] = 100

# Page and batch sizes: how many rows one call returns or touches.
DEFAULT_PAGE_SIZE: Final[int] = 100
MAX_PAGE_SIZE: Final[int] = 500
DEFAULT_MESSAGE_PAGE: Final[int] = 50
MAX_MESSAGE_PAGE: Final[int] = 500
MAX_UNACKED_PER_PAIR: Final[int] = 1000
MAX_TAGS_PER_CALL: Final[int] = 50
MAX_BULK_IDS: Final[int] = 1000
MAX_PURGE_IDS: Final[int] = 500
MAX_REVIEW_ROWS: Final[int] = 500
MAX_FEED_ROWS: Final[int] = 200
MAX_SAVED_VIEWS: Final[int] = 30
MAX_SAVED_VIEW_NAME_CHARS: Final[int] = 60
MAX_RECORD_TYPE_NAME_CHARS: Final[int] = 100
MAX_RECORD_HISTORY_PAGE: Final[int] = 100
MAX_RECORD_FAILURES: Final[int] = 500
# Entries kept in one record's History; older ones are dropped as new ones are logged.
MAX_RECORD_CHANGES: Final[int] = 200
