"""One poll: read the feed, fetch what is new, update the state.

All network access happens first. The results are then applied in a single transaction of the
store, so two polls that overlap cannot apply the same telegram twice or undo each other.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx

from . import jma
from .codes import AGGREGATE_TYPE, FAMILY_BY_TYPE, FLOOD_TYPES, is_known
from .freshness import FLOOD_WINDOW
from .journal import Delay, Journal
from .page_check import compare
from .state import Engine, Outcome, Reason, State
from .store import Archive, Store
from .telegram import Telegram, parse, type_and_area

log = logging.getLogger(__name__)

AGGREGATE_EVERY: Final = timedelta(minutes=10)
# The aggregate of 12:00 is published at about 12:01.
AGGREGATE_LAG: Final = timedelta(seconds=75)
# A telegram that is listed but cannot be downloaded is tried again for this long.
GIVE_UP_AFTER: Final = timedelta(minutes=10)

NETWORK_ERRORS = (httpx.HTTPError, ValueError, OSError)


@dataclass(frozen=True, slots=True)
class Received:
    telegram: Telegram
    listed_at: datetime | None


@dataclass(frozen=True, slots=True)
class Unreadable:
    id: str
    at: datetime


@dataclass(slots=True)
class Batch:
    """Everything one poll brought in, before it touches the state."""

    received: list[Received] = field(default_factory=list)
    unreadable: list[Unreadable] = field(default_factory=list)
    aggregate: Telegram | None = None
    page: Any = None
    etag: str | None = None
    listed: set[str] | None = None
    is_backfill: bool = False
    reaches_back_to: datetime | None = None
    problems: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PollResult:
    ok: bool
    applied: int
    problems: tuple[str, ...]


class Poller:
    def __init__(
        self,
        store: Store,
        source: jma.Source,
        archive: Archive,
        offices: Mapping[str, str],
        prefecture: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.source = source
        self.archive = archive
        self.engine = Engine(offices)
        self.offices = offices
        # Used to tell whether an unreadable flood telegram could have been about us.
        self.prefecture = prefecture
        self.clock = clock

    def poll(self) -> PollResult:
        started = time.monotonic()
        state, journal = self.store.read()
        batch = Batch()
        try:
            self._fetch_warnings(batch, journal)
        except NETWORK_ERRORS as error:
            batch.problems.append(f"feed: {error}")
        self._fetch_aggregate(batch, state)
        if journal.suspected or batch.aggregate:
            self._fetch_page(batch)

        outcomes: dict[str, Outcome] = {}

        def change(state: State | None, journal: Journal) -> State:
            # Firestore may run this again after a conflict, so it must not keep results.
            outcomes.clear()
            state = state or State.empty(self.offices)
            outcomes.update(self._apply(batch, state, journal))
            return state

        self.store.update(change)
        applied = sum(outcome is Outcome.APPLIED for outcome in outcomes.values())
        for telegram_id, outcome in outcomes.items():
            log.info("telegram", extra={"telegram": telegram_id, "outcome": outcome})
        log.log(
            logging.WARNING if batch.problems else logging.INFO,
            "poll",
            extra={
                "ok": not batch.problems,
                "applied": applied,
                "backfill": batch.is_backfill,
                "problems": batch.problems,
                "seconds": round(time.monotonic() - started, 3),
            },
        )
        return PollResult(not batch.problems, applied, tuple(batch.problems))

    def _fetch_warnings(self, batch: Batch, journal: Journal) -> None:
        first = journal.last_ok_at is None
        feed = self.source.feed(jma.EXTRA, "" if first else journal.extra_etag)
        if feed is None:
            return
        entries = list(feed.entries)
        # The short feed promises only the last ten minutes. After a longer pause, read the long
        # one, which goes back several days.
        oldest = min((entry.updated for entry in entries), default=feed.updated)
        if journal.last_ok_at is None or oldest > journal.last_ok_at:
            long = self.source.feed(jma.EXTRA_LONG)
            if long is not None:
                entries += long.entries
                batch.is_backfill = True
                batch.reaches_back_to = min(
                    (entry.updated for entry in long.entries), default=long.updated
                )
        batch.etag = feed.etag
        batch.listed = {entry.id for entry in entries}
        seen = set(journal.seen)
        wanted = {e.id: e for e in entries if e.id not in seen and self._is_relevant(e.id)}
        for entry in sorted(wanted.values(), key=lambda e: (e.updated, e.id)):
            self._fetch_telegram(batch, entry, feed.published)
        if batch.problems:
            # Without the tag the next poll gets the whole feed again and can retry.
            batch.etag = ""

    def _is_relevant(self, telegram_id: str) -> bool:
        telegram_type, area = type_and_area(telegram_id)
        if telegram_type in FLOOD_TYPES:
            # A river can touch several prefectures, so this is decided after reading it.
            return True
        return telegram_type in FAMILY_BY_TYPE and area in self.offices.values()

    def _fetch_telegram(
        self, batch: Batch, entry: jma.FeedEntry, listed_at: datetime | None
    ) -> None:
        try:
            xml = self.source.telegram(entry.url)
        except NETWORK_ERRORS as error:
            if self.clock() - entry.updated < GIVE_UP_AFTER:
                batch.problems.append(f"{entry.id}: {error}")
            else:
                log.error("telegram not available", extra={"telegram": entry.id})
                batch.unreadable.append(Unreadable(entry.id, entry.updated))
            return
        try:
            telegram = parse(entry.id, xml)
        except ValueError as error:  # TelegramError, or a date or number that is none
            is_flood = type_and_area(entry.id)[0] in FLOOD_TYPES
            log.error("telegram not understood", extra={"error": str(error)})
            self.archive.put(entry.id, xml)
            if not is_flood or self.prefecture.encode() in xml:
                batch.unreadable.append(Unreadable(entry.id, entry.updated))
            return
        if telegram.rivers and not self._touches_us(telegram):
            batch.received.append(Received(telegram, listed_at))
            return
        self.archive.put(entry.id, xml)
        for family, code, name in _unknown_codes(telegram):
            log.error("unknown warning code", extra={"family": family, "code": code, "kind": name})
        batch.received.append(Received(telegram, listed_at))

    def _touches_us(self, telegram: Telegram) -> bool:
        return any(code in self.offices for r in telegram.rivers for code in r.municipalities)

    def _fetch_aggregate(self, batch: Batch, state: State | None) -> None:
        """The aggregate is a safety net, so a failure here does not make the poll fail.

        If it stays away for too long, freshness.judge() notices.
        """
        last = state.aggregate_at if state else None
        if last and self.clock() < last + AGGREGATE_EVERY + AGGREGATE_LAG:
            return
        try:
            feed = self.source.feed(jma.REGULAR)
            entries = [
                e
                for e in (feed.entries if feed else ())
                if type_and_area(e.id)[0] == AGGREGATE_TYPE
            ]
            if not entries:
                return
            newest = max(entries, key=lambda e: e.updated)
            # The time in the feed is when it was sent, a minute or so after the time it stands for.
            if last and newest.updated < last + AGGREGATE_EVERY:
                return
            xml = self.source.telegram(newest.url)
            batch.aggregate = parse(newest.id, xml)
            self.archive.put(newest.id, xml)
        except NETWORK_ERRORS as error:
            log.warning("aggregate not available", extra={"error": str(error)})

    def _fetch_page(self, batch: Batch) -> None:
        try:
            data = []
            for office in sorted(set(self.offices.values())):
                data += self.source.page_data(office)
            batch.page = data
        except (*NETWORK_ERRORS, TypeError) as error:
            log.warning("page data not available", extra={"error": str(error)})

    def _apply(self, batch: Batch, state: State, journal: Journal) -> dict[str, Outcome]:
        now = self.clock()
        outcomes: dict[str, Outcome] = {}
        seen = set(journal.seen)
        for received in batch.received:
            telegram = received.telegram
            if telegram.id in seen:
                continue
            outcome = self.engine.apply(state, telegram)
            outcomes[telegram.id] = outcome
            if outcome is Outcome.APPLIED and not batch.is_backfill:
                journal.add_delay(
                    Delay(
                        telegram=telegram.id,
                        report_at=telegram.report_at,
                        sent_at=telegram.control_at,
                        listed_at=received.listed_at,
                        stored_at=now,
                    )
                )
        for item in batch.unreadable:
            if item.id in seen:
                continue
            telegram_type, area = type_and_area(item.id)
            if telegram_type in FLOOD_TYPES:
                state.floods_known_since = item.at
                outcomes[item.id] = Outcome.APPLIED
            else:
                outcomes[item.id] = self.engine.invalidate(
                    state,
                    FAMILY_BY_TYPE[telegram_type],
                    area,
                    (item.at, 0, item.at),
                    item.id,
                    Reason.UNREADABLE,
                )
        if batch.listed is not None:
            journal.seen = sorted((seen | outcomes.keys()) & batch.listed)
        if batch.etag is not None:
            journal.extra_etag = batch.etag

        back_to = batch.reaches_back_to
        gap = journal.last_ok_at is None or (back_to is not None and back_to > journal.last_ok_at)
        if back_to is not None and (gap or state.floods_known_since is None):
            state.floods_known_since = back_to

        state.forget_rivers(now - FLOOD_WINDOW)

        if batch.aggregate:
            corrected = self.engine.reconcile(state, batch.aggregate)
            if corrected:
                journal.day(now).corrected += len(corrected)
                log.error(
                    "state corrected from the aggregate", extra={"pairs": json.dumps(corrected)}
                )
        if batch.page is not None:
            self._check(batch.page, state, journal, now)
        journal.count_attempt(now, ok=not batch.problems, error="; ".join(batch.problems))
        return outcomes

    def _check(self, page: Any, state: State, journal: Journal, now: datetime) -> None:
        try:
            check = compare(state, page, now)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            log.error("page data has an unexpected form", extra={"error": str(error)})
            return
        if check.mismatches and not journal.suspected:
            journal.suspected = check
            return
        journal.suspected = None
        journal.check = check
        day = journal.day(now)
        day.checks += 1
        if check.mismatches:
            day.mismatches += 1
            log.error("state differs from JMA's page", extra={"count": len(check.mismatches)})


def _unknown_codes(telegram: Telegram) -> list[tuple[str, str, str]]:
    if telegram.rivers:
        kinds = [("flood", river.kind) for river in telegram.rivers if river.kind]
    else:
        family = FAMILY_BY_TYPE[telegram.type]
        kinds = [(family, kind) for active in telegram.areas.values() for kind in active]
    unknown = {(f, k.code, k.name) for f, k in kinds if not is_known(f, k.code)}
    return sorted(unknown)
