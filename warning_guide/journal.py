"""What the poller remembers about its own work: freshness, delays, missed polls, checks."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Final

import msgspec

JST: Final = timezone(timedelta(hours=9))
POLL_INTERVAL: Final = timedelta(minutes=1)
KEEP_DELAYS: Final = 500
KEEP_DAYS: Final = 30


@dataclass(frozen=True, slots=True)
class Delay:
    """The way of one telegram from JMA to this service."""

    telegram: str
    # Time printed in the telegram. JMA gives it in whole minutes.
    report_at: datetime
    # Time JMA's system sent it, to the second.
    sent_at: datetime
    # When the feed file that first listed it was written.
    listed_at: datetime | None
    stored_at: datetime


@dataclass(slots=True)
class Day:
    polls: int = 0
    failed: int = 0
    missed: int = 0
    corrected: int = 0
    checks: int = 0
    mismatches: int = 0


@dataclass(frozen=True, slots=True)
class Mismatch:
    municipality: str
    only_here: tuple[str, ...]
    only_page: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Check:
    """One comparison with the data behind JMA's own warning page."""

    at: datetime
    compared: int
    unknown: int
    mismatches: tuple[Mismatch, ...]


@dataclass(slots=True)
class Journal:
    last_attempt_at: datetime | None = None
    last_ok_at: datetime | None = None
    last_error: str = ""
    extra_etag: str = ""
    # Telegrams that were handled and are still listed in the feed.
    seen: list[str] = field(default_factory=list)
    delays: list[Delay] = field(default_factory=list)
    days: dict[str, Day] = field(default_factory=dict)
    check: Check | None = None
    # A difference counts only if it is still there a minute later: the page and the feed are not
    # updated in the same second.
    suspected: Check | None = None

    def day(self, now: datetime) -> Day:
        key = now.astimezone(JST).date().isoformat()
        if key not in self.days:
            self.days[key] = Day()
            for old in sorted(self.days)[:-KEEP_DAYS]:
                del self.days[old]
        return self.days[key]

    def count_attempt(self, now: datetime, ok: bool, error: str = "") -> None:
        day = self.day(now)
        day.polls += 1
        if self.last_attempt_at:
            day.missed += max(0, round((now - self.last_attempt_at) / POLL_INTERVAL) - 1)
        self.last_attempt_at = now
        self.last_error = error
        if ok:
            self.last_ok_at = now
        else:
            day.failed += 1

    def add_delay(self, delay: Delay) -> None:
        self.delays = [*self.delays, delay][-KEEP_DELAYS:]


@dataclass(frozen=True, slots=True)
class Spread:
    count: int
    median: float
    p90: float
    maximum: float


def spread(seconds: list[float]) -> Spread | None:
    if not seconds:
        return None
    ordered = sorted(seconds)
    return Spread(
        count=len(ordered),
        median=statistics.median(ordered),
        p90=ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))],
        maximum=ordered[-1],
    )


def encode(journal: Journal) -> str:
    return msgspec.json.encode(journal).decode()


def decode(text: str) -> Journal:
    return msgspec.json.decode(text, type=Journal)
