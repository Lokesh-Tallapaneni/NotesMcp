"""Days and times on the pages are the server's (NOTESMCP_TIMEZONE), never the browser's (S4-02).

Activity grouped its rows by the browser's midnight while labelling each group with the server's
day, so with the two zones apart one day could split in two or land under the wrong heading.
ds.js has NM.dayKey and NM.clockIn for the server's calendar and clock.
"""

from __future__ import annotations

import re
from pathlib import Path

import notesmcp

STATIC = Path(notesmcp.__file__).parent / "web" / "static"
BROWSER_ZONE = re.compile(
    r"\.(setHours|toLocaleTimeString|toLocaleDateString)\(|new Date\([^)]*\)\.toLocaleString\("
)
# upcoming.js does calendar arithmetic on dates built from server-zone keys (NM.fromYmd); it reads
# no instant in the browser's zone.
ALLOWED = {("upcoming.js", "setHours")}


def test_no_page_reads_a_day_or_time_in_the_browsers_zone() -> None:
    offenders = []
    for f in sorted(STATIC.glob("*.js")):
        if f.name == "ds.js":
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for m in BROWSER_ZONE.finditer(line):
                what = m.group(1) or "toLocaleString"
                # Formatting a date that names its zone, or a server day key anchored at noon,
                # reads no instant in the browser's zone.
                if what == "toLocaleDateString" and ("timeZone" in line or "T12:00:00" in line):
                    continue
                if (f.name, what) not in ALLOWED:
                    offenders.append(f"{f.name}:{n} {what}")
    assert offenders == []
