"""Compares the state with the data behind JMA's own warning page.

The page data is made by JMA from the same telegrams with different software, which makes it a
good check and a bad source: it has no published format and has changed without notice before.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from .journal import Check, Mismatch
from .state import State
from .telegram import LIFTED


def page_codes(data: Iterable[Any]) -> dict[str, set[str]]:
    """Municipality code to the codes of the warnings shown on the page."""
    shown: dict[str, set[str]] = {}
    for report in data:
        for item in report.get("warning", {}).get("class20Items", ()):
            codes = shown.setdefault(item["areaCode"], set())
            for kind in item["kinds"]:
                if kind.get("code") and kind["status"] != LIFTED:
                    codes.add(kind["code"])
    return shown


def compare(state: State, data: Iterable[Any], now: datetime) -> Check:
    shown = page_codes(data)
    if not shown:
        raise ValueError("the page data contains no municipalities")
    mismatches = []
    compared = unknown = 0
    for code, families in state.areas.items():
        if code not in shown or not all(entry.is_known for entry in families.values()):
            unknown += 1
            continue
        compared += 1
        here = {kind.code for entry in families.values() for kind in entry.kinds}
        if here != shown[code]:
            mismatches.append(
                Mismatch(
                    municipality=code,
                    only_here=tuple(sorted(here - shown[code])),
                    only_page=tuple(sorted(shown[code] - here)),
                )
            )
    return Check(at=now, compared=compared, unknown=unknown, mismatches=tuple(mismatches))
