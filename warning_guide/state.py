"""The warnings in force, and the rules by which a telegram changes them.

The state holds one entry for each municipality and warning family, and one for each river with
a flood forecast. An entry only changes when something newer arrives, so telegrams can be applied
late, twice or in the wrong order without doing harm.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Final

import msgspec

from .codes import AGGREGATE_TYPE, FAMILIES, FAMILY_BY_CODE, FAMILY_BY_TYPE
from .telegram import ActiveKind, Telegram

Order = tuple[datetime, int, datetime]

# The aggregate telegram is a snapshot taken every ten minutes. A warning issued in the minutes
# before it may not be in it yet, so the snapshot only overrules entries that are older than this.
# docs/measurements.md has the observed lag.
AGGREGATE_GRACE: Final = timedelta(minutes=5)

_BEGINNING: Final = datetime(1970, 1, 1, tzinfo=UTC)
NEVER: Final[Order] = (_BEGINNING, 0, _BEGINNING)


class Basis(StrEnum):
    TELEGRAM = "telegram"
    AGGREGATE = "aggregate"
    UNKNOWN = "unknown"


class Reason(StrEnum):
    """Why an entry is unknown."""

    NO_DATA = "no_data"
    CANCELLED = "cancelled"
    UNREADABLE = "unreadable"


class Outcome(StrEnum):
    APPLIED = "applied"
    OLDER = "older"
    NOT_LIVE = "not_live"
    OUTSIDE = "outside"


@dataclass(slots=True)
class Entry:
    basis: Basis = Basis.UNKNOWN
    reason: Reason | None = Reason.NO_DATA
    kinds: tuple[ActiveKind, ...] = ()
    report_at: datetime | None = None
    # Report time of the telegram that brought the present set of kinds. Repeating a warning that
    # is already in force does not change it.
    since: datetime | None = None
    order: Order = NEVER
    source: str = ""
    # Report time of the newest aggregate that says the same as this entry.
    confirmed_at: datetime | None = None

    @property
    def is_known(self) -> bool:
        return self.basis is not Basis.UNKNOWN


@dataclass(slots=True)
class RiverEntry:
    name: str
    municipalities: tuple[str, ...]
    entry: Entry


@dataclass(slots=True)
class State:
    areas: dict[str, dict[str, Entry]] = field(default_factory=dict)
    rivers: dict[str, RiverEntry] = field(default_factory=dict)
    # No flood telegram since this moment has been missed. There is no aggregate for rivers, so
    # "nothing in force" can only be said for the time that was actually watched.
    floods_known_since: datetime | None = None
    aggregate_at: datetime | None = None

    @classmethod
    def empty(cls, municipalities: Mapping[str, str]) -> State:
        return cls(areas={code: {f: Entry() for f in FAMILIES} for code in municipalities})

    def rivers_of(self, municipality: str) -> list[RiverEntry]:
        rivers = [r for r in self.rivers.values() if municipality in r.municipalities]
        return sorted(rivers, key=lambda river: river.name)

    def forget_rivers(self, before: datetime) -> None:
        """Drops rivers with nothing in force that have been quiet since `before`.

        This also ends the unknown state after a withdrawn telegram. No aggregate would do it, and
        while a flood warning is in force new telegrams keep coming.
        """
        self.rivers = {
            code: river
            for code, river in self.rivers.items()
            if river.entry.kinds or river.entry.order[0] >= before
        }


class Engine:
    """Applies telegrams to a state.

    `offices` maps each municipality that is followed to the forecast area its warnings are issued
    for, which is the last part of a telegram's file name (400000 for Fukuoka Prefecture).
    """

    def __init__(self, offices: Mapping[str, str]) -> None:
        self.offices = offices

    def apply(self, state: State, telegram: Telegram) -> Outcome:
        if not telegram.is_live:
            return Outcome.NOT_LIVE
        if telegram.type == AGGREGATE_TYPE:
            raise ValueError("use reconcile() for the aggregate telegram")
        if telegram.rivers:
            return self._apply_rivers(state, telegram)
        family = FAMILY_BY_TYPE[telegram.type]
        if telegram.is_cancellation:
            return self.invalidate(
                state,
                family,
                telegram.office_area,
                telegram.order,
                telegram.id,
                Reason.CANCELLED,
            )
        new = {
            code: Entry(
                basis=Basis.TELEGRAM,
                reason=None,
                kinds=kinds,
                report_at=telegram.report_at,
                order=telegram.order,
                source=telegram.id,
            )
            for code, kinds in telegram.areas.items()
            if code in self.offices
        }
        return self._replace(state, family, new)

    def invalidate(
        self,
        state: State,
        family: str,
        office_area: str,
        order: Order,
        source: str,
        reason: Reason,
    ) -> Outcome:
        """Marks a family as unknown.

        A cancelled telegram does not say what was true before it, and an unreadable one may
        have announced anything. Showing the previous state would be a guess. The next aggregate
        fills the gap, normally within a quarter of an hour.
        """
        new = {
            code: Entry(reason=reason, report_at=order[0], order=order, source=source)
            for code, office in self.offices.items()
            if office == office_area
        }
        return self._replace(state, family, new)

    def reconcile(self, state: State, aggregate: Telegram) -> list[tuple[str, str]]:
        """Compares the state with the aggregate telegram and adopts it where they differ.

        Returns the (municipality, family) pairs that had to be corrected. A pair that was unknown
        before is filled in but not counted as a correction.
        """
        if not aggregate.is_live or aggregate.is_cancellation:
            return []
        if state.aggregate_at and aggregate.report_at <= state.aggregate_at:
            return []
        cutoff = aggregate.report_at - AGGREGATE_GRACE
        corrected = []
        for code in self.offices:
            if code not in aggregate.areas:
                continue
            by_family: dict[str, list[ActiveKind]] = {family: [] for family in FAMILIES}
            for kind in aggregate.areas[code]:
                by_family[FAMILY_BY_CODE.get(kind.code, "other")].append(kind)
            for family, kinds in by_family.items():
                entry = state.areas[code][family]
                if entry.order[0] > cutoff:
                    continue
                if entry.is_known and _codes(entry.kinds) == _codes(kinds):
                    entry.confirmed_at = aggregate.report_at
                    continue
                if entry.is_known:
                    corrected.append((code, family))
                new = Entry(
                    basis=Basis.AGGREGATE,
                    reason=None,
                    kinds=tuple(kinds),
                    report_at=aggregate.report_at,
                    order=(cutoff, 0, cutoff),
                    source=aggregate.id,
                    confirmed_at=aggregate.report_at,
                )
                _set(state, code, family, new)
        state.aggregate_at = aggregate.report_at
        return corrected

    def _replace(self, state: State, family: str, new: dict[str, Entry]) -> Outcome:
        if not new:
            return Outcome.OUTSIDE
        outcome = Outcome.OLDER
        for code, entry in new.items():
            if entry.order > state.areas[code][family].order:
                _set(state, code, family, entry)
                outcome = Outcome.APPLIED
        return outcome

    def _apply_rivers(self, state: State, telegram: Telegram) -> Outcome:
        outcome = Outcome.OUTSIDE
        for river in telegram.rivers:
            known = state.rivers.get(river.code)
            followed = tuple(c for c in river.municipalities if c in self.offices)
            if not followed and not known:
                continue
            if known and telegram.order <= known.entry.order:
                outcome = Outcome.OLDER if outcome is Outcome.OUTSIDE else outcome
                continue
            entry = Entry(
                basis=Basis.TELEGRAM,
                reason=None,
                kinds=(river.kind,) if river.kind else (),
                report_at=telegram.report_at,
                order=telegram.order,
                source=telegram.id,
            )
            if telegram.is_cancellation:
                entry.basis, entry.reason, entry.kinds = Basis.UNKNOWN, Reason.CANCELLED, ()
            _carry_since(known.entry if known else None, entry)
            state.rivers[river.code] = RiverEntry(
                name=river.name or (known.name if known else ""),
                # A telegram that lists no municipality keeps the list of the one before it.
                municipalities=followed or (known.municipalities if known else ()),
                entry=entry,
            )
            outcome = Outcome.APPLIED
        return outcome


def _set(state: State, code: str, family: str, new: Entry) -> None:
    old = state.areas[code][family]
    _carry_since(old, new)
    state.areas[code][family] = new


def _carry_since(old: Entry | None, new: Entry) -> None:
    same = (
        old is not None and old.is_known == new.is_known and _codes(old.kinds) == _codes(new.kinds)
    )
    new.since = old.since if old is not None and same else new.report_at


def _codes(kinds: tuple[ActiveKind, ...] | list[ActiveKind]) -> set[str]:
    return {kind.code for kind in kinds}


def encode(state: State) -> str:
    return msgspec.json.encode(state).decode()


def decode(text: str, municipalities: Mapping[str, str]) -> State:
    """Reads a stored state. Municipalities missing from it (after a merger) start as unknown."""
    state = msgspec.json.decode(text, type=State)
    empty = State.empty(municipalities)
    state.areas = {code: state.areas.get(code, empty.areas[code]) for code in municipalities}
    return state
