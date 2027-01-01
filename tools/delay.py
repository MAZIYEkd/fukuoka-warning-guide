"""Measures how long JMA's telegrams take to appear in the feed.

    uv run python tools/delay.py seen.csv

Each line of the file holds: the time (epoch seconds) at which a telegram was first seen in
extra.xml, 1 if it was already there when the logger started, the time in the feed, the office and
the address of the telegram. The logger asks once a minute, so up to 60 seconds of every value
are its own.

Two starting points are used. The time the telegram was sent is part of its file name. The time
of issue, the one printed on JMA's page, is inside the telegram, so the telegrams are downloaded.
"""

from __future__ import annotations

import csv
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from warning_guide.jma import JmaClient
from warning_guide.journal import spread

PAUSE = 0.3  # seconds between downloads
REPORT_TIME = re.compile(rb"<ReportDateTime>([^<]+)</ReportDateTime>")


def main(path: Path) -> None:
    client = JmaClient()
    since_sent: list[float] = []
    since_issue: list[float] = []
    at_start = errors = 0
    moments = set()
    for row in csv.reader(path.open(encoding="utf-8")):
        if len(row) < 5 or row[1] == "-1":
            errors += 1
        elif row[1] == "1":
            at_start += 1
        else:
            seen, url = float(row[0]), row[4]
            moments.add(seen)
            sent = datetime.strptime(Path(url).stem[:14], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
            since_sent.append(seen - sent.timestamp())
            issued = REPORT_TIME.search(client.telegram(url))
            if issued:
                report_at = datetime.fromisoformat(issued[1].decode())
                since_issue.append(seen - report_at.timestamp())
            time.sleep(PAUSE)
    print(f"left out: {at_start} there at the start, {errors} failed requests")
    print(f"telegrams arrived at {len(moments)} different times")
    for name, values in {"since issue": since_issue, "since sent": since_sent}.items():
        found = spread(values)
        if found:
            print(
                f"{name}: n={found.count}, min {min(values):.0f} s, median {found.median:.0f} s, "
                f"90% {found.p90:.0f} s, max {found.maximum:.0f} s"
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
