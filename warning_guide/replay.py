"""Shows a past or sample situation instead of the present one, for tests and demonstrations.

A replay is a folder with telegrams and a file replay.json:

    {"source": "what is replayed, shown on every page",
     "at": "2026-02-17T09:29:00+09:00",
     "areas": {"1410011": "4013000"},
     "telegrams": ["VPWW55_sample.xml", ...]}

JMA publishes its samples of high levels for Yokohama. `areas` says which municipality here
stands in for which one there. Everything else goes through the same code as live telegrams.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from . import municipalities
from .freshness import FLOOD_WINDOW
from .journal import Journal
from .state import Basis, Engine, Entry, State
from .store import Change
from .telegram import parse


class MemoryStore:
    def __init__(self, state: State | None = None, journal: Journal | None = None) -> None:
        self.state = state
        self.journal = journal or Journal()

    def read(self) -> tuple[State | None, Journal]:
        return self.state, self.journal

    def update(self, change: Change) -> None:
        self.state = change(self.state, self.journal)


def load(folder: Path, at: datetime | None = None) -> tuple[MemoryStore, datetime, dict[str, str]]:
    """The store, the time it stands for, and a description for the pages in each language."""
    plan = json.loads((folder / "replay.json").read_text("utf-8"))
    at = at or datetime.fromisoformat(plan["at"])
    offices = municipalities.offices()
    state = State.empty(offices)
    # The samples cover one family each. The others count as "nothing in force".
    state.areas = {
        code: {family: Entry(Basis.AGGREGATE, None, confirmed_at=at) for family in families}
        for code, families in state.areas.items()
    }
    state.aggregate_at = at
    state.floods_known_since = at - 2 * FLOOD_WINDOW
    engine = Engine(offices)
    telegrams = [parse(Path(name).stem, (folder / name).read_bytes()) for name in plan["telegrams"]]
    for telegram in sorted(telegrams, key=lambda t: t.order):
        if telegram.report_at > at:
            continue
        areas = {plan["areas"].get(code, code): kinds for code, kinds in telegram.areas.items()}
        engine.apply(state, replace(telegram, areas=areas))
    journal = Journal(last_attempt_at=at, last_ok_at=at)
    return MemoryStore(state, journal), at, plan["source"]
