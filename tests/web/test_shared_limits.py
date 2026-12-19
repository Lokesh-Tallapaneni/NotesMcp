"""Values the server decides that the web and Android hold too match ``shared_limits.json``.

Android checks its own copies against the same file (``SharedLimitsTest``), so raising the
attachment limit, say, fails here and on the phone instead of the phone refusing valid files.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from notesmcp.core.limits import MAX_ATTACHMENT_BYTES
from notesmcp.services.appearance import DEFAULT_PHONE_TABS
from notesmcp.services.tasks import _COUNTED_TABS
from notesmcp.web.api.archive import CONFIRM_EMPTY

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "notesmcp" / "web" / "static"


def _shared() -> dict[str, Any]:
    path = ROOT / "android" / "fixtures" / "shared_limits.json"
    return dict(json.loads(path.read_text(encoding="utf-8")))


def test_the_server_holds_the_shared_values() -> None:
    shared = _shared()
    assert shared["max_attachment_bytes"] == MAX_ATTACHMENT_BYTES
    assert shared["phone_tabs_default"] == list(DEFAULT_PHONE_TABS)
    assert shared["task_tabs"] == list(_COUNTED_TABS)
    assert shared["empty_archive_confirm"] == CONFIRM_EMPTY


def test_the_web_holds_the_shared_values() -> None:
    shared = _shared()
    attachments = (STATIC / "attachments.js").read_text(encoding="utf-8")
    limit = re.search(r"var MAX = (\d+) \* (\d+) \* (\d+);", attachments)
    assert limit is not None
    a, b, c = (int(n) for n in limit.groups())
    assert a * b * c == shared["max_attachment_bytes"]
    mb = shared["max_attachment_bytes"] // (1024 * 1024)
    assert f"is larger than {mb} MB" in attachments
    lists = (STATIC / "archive.js").read_text(encoding="utf-8")
    assert f'archive.empty("{shared["empty_archive_confirm"]}")' in lists
