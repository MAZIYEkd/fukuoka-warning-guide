"""Measures how long JMA's telegrams take to appear in the feed.

    uv run python tools/delay.py seen.csv

Each line of the file holds: the time (epoch seconds) at which a telegram was first seen in
extra.xml, 1 if it was already there when the logger started, the time in the feed, the office and
the address of the telegram. The logger asks once a minute, so up to 60 seconds of every value
are its own.
"""

from __future__ import annotations

import csv
import sys
from datetime import UTC, datetime
from pathlib import Path

from warning_guide.journal import spread
from warning_guide.telegram import type_and_area


def main(path: Path) -> None:
    delays: dict[str, list[float]] = {"all telegrams": []}
    at_start = errors = 0
    for row in csv.reader(path.open(encoding="utf-8")):
        if len(row) < 5 or row[1] == "-1":
            errors += 1
        elif row[1] == "1":
            at_start += 1
        elif row[1] == "0":
            name = Path(row[4]).stem
            # The file name starts with the time JMA's system sent the telegram, in UTC.
            sent = datetime.strptime(name[:14], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
            seconds = float(row[0]) - sent.timestamp()
            delays["all telegrams"].append(seconds)
            if type_and_area(name)[0].startswith("VPWW"):
                delays.setdefault("warnings (VPWW)", []).append(seconds)
    print(f"left out: {at_start} there at the start, {errors} failed requests")
    for name, values in delays.items():
        found = spread(values)
        if found is None:
            print(f"{name}: none yet")
        else:
            print(
                f"{name}: n={found.count}, min {min(values):.0f} s, median {found.median:.0f} s, "
                f"90% {found.p90:.0f} s, max {found.maximum:.0f} s"
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
