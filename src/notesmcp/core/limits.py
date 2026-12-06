"""The size limits a person or client can hit, defined once.

Each limit is enforced where its data enters; this module only holds the numbers. They are written
down in ``claudedocs/operations-safety.md`` and ``tests/test_limits.py`` fails if the two disagree.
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
