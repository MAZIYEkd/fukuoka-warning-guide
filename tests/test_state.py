from __future__ import annotations

import random
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from warning_guide import state as states
from warning_guide.state import Basis, Engine, Outcome, Reason, State

from .conftest import FIXTURES, FUKUOKA_CITY, YOKOHAMA, codes, load

RAIN = [f"yokohama/{path.stem}" for path in sorted(FIXTURES.glob("yokohama/*VPWW55*.xml"))]
FOUR = "yokohama/20260217002808_0_VPWW55_140000"
FIVE = "yokohama/20260217003023_0_VPWW55_140000"
AGGREGATE = "aggregate/20270101044104_0_VPWS50_010000"
STORM = "fukuoka/20270101024947_0_VPWW58_400000"
ONGA = "flood/20250514004000_0_VXKO50_400000"
OFFICES = {FUKUOKA_CITY: "400000", "4020300": "400000"}


def start(engine: Engine) -> State:
    return State.empty(engine.offices)


def test_rain_goes_up_to_level_5_and_down_again(engine: Engine) -> None:
    state = start(engine)
    seen = []
    for path in RAIN:
        assert engine.apply(state, load(path)) is Outcome.APPLIED
        seen.append(codes(state, YOKOHAMA, "rain"))
    assert seen == [{"10"}, {"03"}, {"43"}, {"33"}, {"43"}, {"03"}, {"10"}, set()]
    entry = state.areas[YOKOHAMA]["rain"]
    assert entry.is_known
    # Nothing was said about the other hazards.
    assert not state.areas[YOKOHAMA]["landslide"].is_known


def test_order_of_arrival_does_not_matter(engine: Engine) -> None:
    paths = [f"yokohama/{p.stem}" for p in FIXTURES.glob("yokohama/*.xml")]
    telegrams = [load(path) for path in paths if "VPWW57" not in path]
    until = datetime.fromisoformat("2026-02-17T09:30:00+09:00")
    telegrams = [t for t in telegrams if t.report_at <= until]
    for seed in range(20):
        state = start(engine)
        random.Random(seed).shuffle(telegrams)
        for telegram in telegrams:
            engine.apply(state, telegram)
        assert codes(state, YOKOHAMA, "rain") == {"33"}
        assert codes(state, YOKOHAMA, "landslide") == {"39"}


def test_same_telegram_twice_changes_nothing(engine: Engine) -> None:
    state = start(engine)
    engine.apply(state, load(FOUR))
    before = states.encode(state)
    assert engine.apply(state, load(FOUR)) is Outcome.OLDER
    assert states.encode(state) == before


@pytest.mark.parametrize("status", ["訓練", "試験"])
def test_training_and_test_telegrams_are_ignored(engine: Engine, status: str) -> None:
    state = start(engine)
    assert engine.apply(state, load(FIVE, Status=status)) is Outcome.NOT_LIVE
    assert states.encode(state) == states.encode(start(engine))


def test_correction_with_the_same_report_time_wins(engine: Engine) -> None:
    state = start(engine)
    engine.apply(state, load(FIVE))
    # The corrected telegram has the report time of the first one and was sent later.
    report = "2026-02-17T09:30:00+09:00"
    correction = load(FOUR, InfoType="訂正", ReportDateTime=report, DateTime="2026-02-17T00:33:00Z")
    assert engine.apply(state, correction) is Outcome.APPLIED
    assert codes(state, YOKOHAMA, "rain") == {"43"}
    assert engine.apply(state, load(FIVE)) is Outcome.OLDER


def test_cancelled_telegram_makes_the_family_unknown(engine: Engine) -> None:
    state = start(engine)
    engine.apply(state, load(FOUR))
    engine.apply(state, load("yokohama/20260217002808_0_VPWW56_140000"))
    engine.apply(state, load(FOUR, InfoType="取消", DateTime="2026-02-17T00:29:00Z"))
    entry = state.areas[YOKOHAMA]["rain"]
    assert (entry.basis, entry.reason, entry.kinds) == (Basis.UNKNOWN, Reason.CANCELLED, ())
    assert codes(state, YOKOHAMA, "landslide") == {"49"}
    # The next telegram ends it.
    engine.apply(state, load(FIVE))
    assert codes(state, YOKOHAMA, "rain") == {"33"}


def test_late_cancellation_of_an_old_telegram_is_ignored(engine: Engine) -> None:
    state = start(engine)
    engine.apply(state, load(FIVE))
    assert engine.apply(state, load(FOUR, InfoType="取消")) is Outcome.OLDER
    assert codes(state, YOKOHAMA, "rain") == {"33"}


def test_since_stays_while_the_warning_stays(engine: Engine) -> None:
    state = start(engine)
    first = load(FOUR)
    engine.apply(state, first)
    engine.apply(state, load(FOUR, ReportDateTime="2026-02-17T09:29:30+09:00"))
    entry = state.areas[YOKOHAMA]["rain"]
    assert entry.report_at != first.report_at
    assert entry.since == first.report_at


def test_aggregate_fills_what_is_unknown() -> None:
    engine = Engine(OFFICES)
    state = State.empty(OFFICES)
    assert engine.reconcile(state, load(AGGREGATE)) == []
    assert all(entry.is_known for entry in state.areas[FUKUOKA_CITY].values())
    assert codes(state, FUKUOKA_CITY, "wind") == {"13"}
    assert codes(state, FUKUOKA_CITY, "wave") == {"16"}
    assert codes(state, "4020300", "wind") == set()


def test_aggregate_confirms_and_corrects() -> None:
    engine = Engine(OFFICES)
    state = State.empty(OFFICES)
    engine.apply(state, load("fukuoka/20261231211538_0_VPWW58_400000"))  # snowstorm warning
    engine.apply(state, load("fukuoka/20261231094649_0_VPWW59_400000"))
    # The telegram that lowered the storm warning at 11:49 never arrived.
    assert engine.reconcile(state, load(AGGREGATE)) == [(FUKUOKA_CITY, "wind")]
    assert codes(state, FUKUOKA_CITY, "wind") == {"13"}
    wave = state.areas[FUKUOKA_CITY]["wave"]
    assert wave.basis is Basis.TELEGRAM
    assert wave.confirmed_at == load(AGGREGATE).report_at


def test_aggregate_does_not_overrule_a_telegram_of_the_same_minutes() -> None:
    engine = Engine(OFFICES)
    state = State.empty(OFFICES)
    engine.apply(state, load(STORM, ReportDateTime="2027-01-01T13:38:00+09:00"))
    snapshot = load(AGGREGATE)
    snapshot.areas[FUKUOKA_CITY] = ()
    assert engine.reconcile(state, snapshot) == []
    assert codes(state, FUKUOKA_CITY, "wind") == {"13"}


def test_older_aggregate_is_ignored() -> None:
    engine = Engine(OFFICES)
    state = State.empty(OFFICES)
    engine.reconcile(state, load(AGGREGATE))
    old = load(AGGREGATE, ReportDateTime="2027-01-01T13:30:00+09:00")
    old.areas[FUKUOKA_CITY] = ()
    assert engine.reconcile(state, old) == []
    assert codes(state, FUKUOKA_CITY, "wind") == {"13"}


def test_rivers_follow_their_telegrams() -> None:
    iizuka = {"4020500": "400000"}
    engine = Engine(iizuka)
    state = State.empty(iizuka)
    assert engine.apply(state, load(ONGA)) is Outcome.APPLIED
    (river,) = state.rivers_of("4020500")
    assert [kind.code for kind in river.entry.kinds] == ["20"]
    assert river.municipalities == ("4020500",)

    lifted = load(ONGA, ReportDateTime="2025-05-14T12:00:00+09:00")
    lifted = replace(lifted, rivers=tuple(replace(r, kind=None) for r in lifted.rivers))
    engine.apply(state, lifted)
    assert state.rivers_of("4020500")[0].entry.kinds == ()
    assert engine.apply(state, load(ONGA)) is Outcome.OLDER


def test_cancelled_flood_telegram() -> None:
    iizuka = {"4020500": "400000"}
    engine = Engine(iizuka)
    state = State.empty(iizuka)
    engine.apply(state, load(ONGA))
    cancelled = load(ONGA, InfoType="取消", DateTime="2025-05-14T00:45:00Z")
    engine.apply(state, cancelled)
    (river,) = state.rivers_of("4020500")
    assert river.entry.reason is Reason.CANCELLED
    state.forget_rivers(cancelled.report_at + timedelta(days=3))
    assert state.rivers == {}


def test_other_rivers_are_outside() -> None:
    engine = Engine(OFFICES)
    state = State.empty(OFFICES)
    tone = load("flood/20260403055415_0_VXKO50_100000", Status="通常")
    assert engine.apply(state, tone) is Outcome.OUTSIDE
    assert state.rivers == {}


def test_state_survives_storage(engine: Engine) -> None:
    state = start(engine)
    engine.apply(state, load("yokohama/20260216015902_0_VPWW57_140000"))
    copy = states.decode(states.encode(state), engine.offices)
    assert copy == state
    # A municipality that is new in the table starts as unknown.
    larger = states.decode(states.encode(state), {**engine.offices, "1": "140000"})
    assert not larger.areas["1"]["rain"].is_known
