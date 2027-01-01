"""Decides whether the stored state may still be shown as current."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from .journal import Journal
from .state import State

# Five polls in a row have failed or did not happen.
POLL_LIMIT: Final = timedelta(minutes=5)
# The aggregate telegram arrives every ten minutes, in every weather. In the week before 1 January
# 2027 the longest gap was 14 minutes. If it stays away, the feed is frozen even though it can
# still be read, which is exactly what happened to the old JSON of JMA's warning page.
AGGREGATE_LIMIT: Final = timedelta(minutes=35)
# How long the feeds must have been watched before "no flood warning" can be said.
FLOOD_WINDOW: Final = timedelta(days=3)


class Problem(StrEnum):
    NO_DATA = "no_data"
    POLL_OLD = "poll_old"
    SOURCE_OLD = "source_old"


@dataclass(frozen=True, slots=True)
class Freshness:
    problem: Problem | None
    # The state is known to be right up to this moment.
    checked_at: datetime | None
    floods_known: bool

    @property
    def is_current(self) -> bool:
        return self.problem is None


def judge(state: State | None, journal: Journal, now: datetime) -> Freshness:
    if state is None or journal.last_ok_at is None:
        return Freshness(Problem.NO_DATA, None, floods_known=False)
    since = state.floods_known_since
    floods_known = since is not None and now - since >= FLOOD_WINDOW
    if now - journal.last_ok_at > POLL_LIMIT:
        return Freshness(Problem.POLL_OLD, journal.last_ok_at, floods_known)
    if state.aggregate_at is None:
        return Freshness(Problem.NO_DATA, None, floods_known)
    if now - state.aggregate_at > AGGREGATE_LIMIT:
        return Freshness(Problem.SOURCE_OLD, state.aggregate_at, floods_known)
    return Freshness(None, journal.last_ok_at, floods_known)
