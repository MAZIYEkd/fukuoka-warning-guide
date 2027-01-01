"""Replays the telegrams of the last days and compares the result with what JMA shows.

    uv run python tools/replay.py fetch        # all of Japan, about 2,000 small files and 4 MB
    uv run python tools/replay.py compare
    uv run python tools/replay.py compare --leave-out 50     # loses every 50th telegram

The telegrams go through the parser and the engine of the service, but for every municipality in
Japan, because one prefecture in one quiet week is a small sample. Two independent comparisons
follow:

1. The final state against the data of JMA's warning page, fetched in the same minute.
2. The state at the time of every aggregate telegram against that aggregate. This covers the
   whole week, not only its last minute.

The third form is a check of the check: the differences have to show up.

Only state that came from the telegrams themselves is compared. The aggregates are never used to
fill gaps here, otherwise the second comparison would compare them with themselves.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from warning_guide import jma
from warning_guide.codes import AGGREGATE_TYPE, FAMILIES, FAMILY_BY_CODE, FAMILY_BY_TYPE
from warning_guide.page_check import page_codes
from warning_guide.state import AGGREGATE_GRACE, Basis, Engine, State
from warning_guide.telegram import Telegram, parse, type_and_area

PAGE_ALL = "https://www.jma.go.jp/bosai/warning/data/r8/map.json"
PAUSE = 0.3  # seconds between downloads


def fetch(folder: Path, aggregate_every: int) -> None:
    (folder / "xml").mkdir(parents=True, exist_ok=True)
    client = jma.JmaClient(timeout=30)
    warnings, schedule = client.feed(jma.EXTRA_LONG), client.feed(jma.REGULAR_LONG)
    if warnings is None or schedule is None:
        raise SystemExit("the feeds are empty")
    entries = [e for e in warnings.entries if type_and_area(e.id)[0] in FAMILY_BY_TYPE]
    aggregates = sorted(
        (e for e in schedule.entries if type_and_area(e.id)[0] == AGGREGATE_TYPE),
        key=lambda e: e.updated,
        reverse=True,
    )
    # The last twelve hours in full, before that a sample.
    entries += aggregates[:72] + aggregates[72::aggregate_every]
    for number, entry in enumerate(entries):
        path = folder / "xml" / f"{entry.id}.xml"
        if not path.exists():
            path.write_bytes(client.telegram(entry.url))
            time.sleep(PAUSE)
        if number % 200 == 0:
            print(f"{number} of {len(entries)}")
    # Last, so that the page is not older than the telegrams.
    short = client.feed(jma.EXTRA)
    page = httpx.get(PAGE_ALL, timeout=30).raise_for_status().json()
    (folder / "page.json").write_text(json.dumps(page, ensure_ascii=False))
    late = (
        {e.id for e in short.entries if type_and_area(e.id)[0] in FAMILY_BY_TYPE}
        if short
        else set()
    )
    missing = late - {path.stem for path in (folder / "xml").iterdir()}
    listed = [e.id for e in entries] + sorted(late)
    (folder / "index.json").write_text(
        json.dumps({"at": datetime.now(UTC).isoformat(), "ids": listed})
    )
    for entry in short.entries if short else ():
        if entry.id in missing:
            (folder / "xml" / f"{entry.id}.xml").write_bytes(client.telegram(entry.url))
    print(f"{len(entries)} telegrams, {len(missing)} arrived during the download")


def compare(folder: Path, leave_out: int) -> None:
    ids = json.loads((folder / "index.json").read_text())["ids"]
    telegrams: list[Telegram] = []
    aggregates: list[Telegram] = []
    for telegram_id in sorted(set(ids)):
        telegram = parse(telegram_id, (folder / "xml" / f"{telegram_id}.xml").read_bytes())
        (aggregates if telegram.type == AGGREGATE_TYPE else telegrams).append(telegram)
    telegrams.sort(key=lambda t: t.control_at)
    if leave_out:
        del telegrams[leave_out - 1 :: leave_out]
    aggregates.sort(key=lambda t: t.control_at)
    print(f"telegrams: {len(telegrams)}, by type {dict(Counter(t.type for t in telegrams))}")
    print(f"status and kind: {dict(Counter((t.status, t.info_type) for t in telegrams))}")

    offices = {code: t.office_area for t in telegrams for code in t.areas}
    offices |= {code: "" for a in aggregates for code in a.areas if code not in offices}
    engine, state = Engine(offices), State.empty(offices)

    waiting = list(telegrams)
    same = same_in_force = young = 0
    different: list[tuple[str, str, str, str]] = []
    for aggregate in aggregates:
        while waiting and waiting[0].control_at <= aggregate.control_at:
            engine.apply(state, waiting.pop(0))
        for code, kinds in aggregate.areas.items():
            shown: dict[str, set[str]] = {family: set() for family in FAMILIES}
            for kind in kinds:
                shown[FAMILY_BY_CODE[kind.code]].add(kind.code)
            for family in FAMILIES:
                entry = state.areas[code][family]
                if entry.basis is not Basis.TELEGRAM or entry.report_at is None:
                    continue
                here = {kind.code for kind in entry.kinds}
                if here == shown[family]:
                    same += 1
                    same_in_force += bool(here)
                elif entry.report_at > aggregate.report_at - AGGREGATE_GRACE:
                    young += 1
                    age = aggregate.report_at - entry.report_at
                    lag[round(age / timedelta(minutes=1))] += 1
                else:
                    different.append((aggregate.id, code, family, entry.source))
    print(f"\n{len(aggregates)} aggregates, {same + young + len(different)} comparisons")
    print(f"  same {same}, of which {same_in_force} with something in force")
    print(f"  different but issued less than {AGGREGATE_GRACE} before the aggregate: {young}")
    print(f"  minutes between telegram and aggregate for those: {dict(sorted(lag.items()))}")
    print(f"  different: {len(different)}")
    for row in different[:20]:
        print("   ", *row)

    for telegram in waiting:
        engine.apply(state, telegram)
    page = page_codes(json.loads((folder / "page.json").read_text()))
    for name, chosen in {
        "Fukuoka": [c for c in page if offices.get(c) == "400000"],
        "all of Japan": [c for c in page if c in offices],
    }.items():
        compare_page(name, state, page, chosen)


lag: Counter[int] = Counter()


def compare_page(name: str, state: State, page: dict[str, set[str]], chosen: list[str]) -> None:
    pairs = complete = equal = in_force = 0
    different = []
    for code in chosen:
        families = state.areas[code]
        known = {f for f, e in families.items() if e.basis is Basis.TELEGRAM}
        here = {kind.code for f in known for kind in families[f].kinds}
        there = {c for c in page[code] if FAMILY_BY_CODE[c] in known}
        outside = page[code] - there
        pairs += len(known)
        in_force += bool(page[code])
        if outside:
            # Something is in force that was announced before the window of the feed.
            different.append((code, "before the window", sorted(outside)))
        elif here == there:
            equal += 1
        else:
            different.append((code, sorted(here), sorted(there)))
        complete += len(known) == len(FAMILIES)
    print(f"\n{name}, final state against JMA's page: {len(chosen)} municipalities")
    print(f"  {in_force} with something in force, {pairs} families known from telegrams")
    print(f"  same {equal}, different {len(different)}")
    for row in different[:20]:
        print("   ", *row)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("fetch", "compare"))
    parser.add_argument("--folder", type=Path, default=Path("replay-data"))
    parser.add_argument("--aggregate-every", type=int, default=6)
    parser.add_argument("--leave-out", type=int, default=0, metavar="N")
    arguments = parser.parse_args()
    if arguments.command == "fetch":
        fetch(arguments.folder, arguments.aggregate_every)
    else:
        compare(arguments.folder, arguments.leave_out)


if __name__ == "__main__":
    main()
