"""What the pages, the feed and the API say about one municipality, before any wording."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .codes import FAMILIES, UNKNOWN_HAZARD, Kind, kind_of
from .freshness import Freshness
from .state import Basis, Entry, Reason, State
from .telegram import Expected


@dataclass(frozen=True, slots=True)
class Item:
    kind: Kind
    family: str
    river: str
    status: str
    expected: tuple[Expected, ...]
    # None if only the aggregate telegram confirms the warning; it has no usable issue time.
    issued_at: datetime | None
    confirmed_at: datetime | None
    source: str

    @property
    def is_lowered(self) -> bool:
        """A status like 危険警報から警報 is only used when a weaker warning follows."""
        return "から" in self.status

    @property
    def has_text(self) -> bool:
        return self.kind.hazard != UNKNOWN_HAZARD

    @property
    def text_key(self) -> str:
        return f"{self.kind.hazard}.{int(self.kind.tier)}"


@dataclass(frozen=True, slots=True)
class Situation:
    items: tuple[Item, ...]
    unknown: dict[Reason, tuple[str, ...]]
    floods_known: bool
    floods_known_since: datetime | None

    @property
    def is_complete(self) -> bool:
        """Only then does an empty list mean that nothing is in force."""
        return not self.unknown and self.floods_known

    @property
    def level(self) -> int | None:
        """The highest alert level in force."""
        return max((i.kind.level for i in self.items if i.kind.level), default=None)

    @property
    def has_item_without_level(self) -> bool:
        return any(item.kind.level is None for item in self.items)


def situation(state: State, freshness: Freshness, municipality: str) -> Situation:
    families = state.areas[municipality]
    items = [item for name in FAMILIES for item in _items(name, families[name])]
    unknown: dict[Reason, tuple[str, ...]] = {}
    for name in FAMILIES:
        reason = families[name].reason
        if not families[name].is_known and reason:
            unknown[reason] = (*unknown.get(reason, ()), name)

    floods_known = freshness.floods_known
    for river in state.rivers_of(municipality):
        items += _items("flood", river.entry, river.name)
        floods_known = floods_known and river.entry.is_known
    # The most serious first; among equals, the ones with an alert level.
    items.sort(key=lambda i: (-int(i.kind.tier), i.kind.level is None))
    return Situation(tuple(items), unknown, floods_known, state.floods_known_since)


def _items(family: str, entry: Entry, river: str = "") -> list[Item]:
    from_telegram = entry.basis is Basis.TELEGRAM
    return [
        Item(
            kind=kind_of(family, kind.code, kind.name),
            family=family,
            river=river,
            status=kind.status,
            expected=kind.expected,
            issued_at=entry.report_at if from_telegram else None,
            confirmed_at=entry.confirmed_at,
            source=entry.source,
        )
        for kind in entry.kinds
    ]
