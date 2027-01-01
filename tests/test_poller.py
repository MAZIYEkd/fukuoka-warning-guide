from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from warning_guide import jma
from warning_guide.freshness import Problem, judge
from warning_guide.state import Basis, Reason

from .conftest import FIXTURES, FUKUOKA_CITY, World, codes, edit, read

MORNING = "fukuoka/20261231211538_0_VPWW58_400000"  # snowstorm warning
NOON = "fukuoka/20270101024947_0_VPWW58_400000"  # lowered to an advisory
WAVES = "fukuoka/20261231094649_0_VPWW59_400000"
AGGREGATE = "aggregate/20270101044104_0_VPWS50_010000"
TEST_ONLY = "test/20260402045223_0_VPWW55_400000"
ONGA = "flood/20250514004000_0_VXKO50_400000"


def long_ago(world: World) -> None:
    """The long feed goes back a week, as the real one does."""
    world.jma.feeds[jma.EXTRA_LONG].append(
        jma.FeedEntry(
            "20261225000000_0_VPFJ51_400000", f"{jma.TELEGRAMS}x.xml", world.clock.now - 7 * DAY
        )
    )


DAY = timedelta(days=1)


def test_first_poll_reads_the_long_feed(world: World) -> None:
    long_ago(world)
    world.jma.publish(MORNING, feed=jma.EXTRA_LONG)
    world.jma.publish(NOON)
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    result = world.poll()
    assert result.ok
    assert result.applied == 2
    assert codes(world.state, FUKUOKA_CITY, "wind") == {"13"}
    assert world.state.areas[FUKUOKA_CITY]["wind"].basis is Basis.TELEGRAM
    # Nothing came about waves in this window; the aggregate knows.
    assert world.state.areas[FUKUOKA_CITY]["wave"].basis is Basis.AGGREGATE
    assert world.state.floods_known_since == world.clock.now - 7 * DAY
    # The delay of telegrams from before the start says nothing about the service.
    assert world.store.journal.delays == []


def test_without_any_source_everything_stays_unknown(world: World) -> None:
    world.poll()
    assert not any(e.is_known for e in world.state.areas[FUKUOKA_CITY].values())
    fresh = judge(world.state, world.store.journal, world.clock.now)
    assert fresh.problem is Problem.NO_DATA


def test_new_telegram_is_stored_applied_and_timed(world: World) -> None:
    world.poll()
    world.clock.now = datetime(2027, 1, 1, 2, 50, 30, tzinfo=UTC)
    world.jma.publish(NOON)
    assert world.poll().applied == 1
    assert world.archive.kept["20270101024947_0_VPWW58_400000"] == read(NOON)
    (delay,) = world.store.journal.delays
    assert (delay.stored_at - delay.report_at).total_seconds() == 90


def test_unchanged_feed_costs_one_request(world: World) -> None:
    world.jma.publish(NOON)
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    world.jma.fetched.clear()
    world.poll(minutes=1)
    assert world.jma.fetched == [jma.EXTRA]


def test_telegram_is_downloaded_and_applied_once(world: World) -> None:
    world.poll()
    world.jma.publish(NOON)
    world.poll(minutes=1)
    world.jma.publish(WAVES)
    world.poll(minutes=1)
    world.poll(minutes=1)
    assert sum(NOON.split("/")[1] in url for url in world.jma.fetched) == 1
    assert len(world.store.journal.delays) == 2


def test_overlapping_polls_apply_a_telegram_once(world: World) -> None:
    world.poll()
    world.jma.publish(NOON)
    world.clock.forward(minutes=1)
    first, second = world.poller(), world.poller()

    # The second poll starts and finishes while the first one is still downloading.
    original = world.jma.telegram
    results = []

    def slow(url: str) -> bytes:
        world.jma.telegram = original  # type: ignore[method-assign]
        results.append(second.poll())
        return original(url)

    world.jma.telegram = slow  # type: ignore[method-assign]
    results.append(first.poll())
    assert sorted(result.applied for result in results) == [0, 1]
    assert len(world.store.journal.delays) == 1


def test_late_telegram_does_not_overwrite_a_newer_one(world: World) -> None:
    world.poll()
    world.jma.publish(NOON)
    world.poll(minutes=1)
    world.jma.publish(MORNING)
    world.poll(minutes=1)
    assert codes(world.state, FUKUOKA_CITY, "wind") == {"13"}


def test_test_telegram_leaves_no_trace_on_the_state(world: World) -> None:
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    world.jma.publish(TEST_ONLY)
    assert world.poll(minutes=1).applied == 0
    assert codes(world.state, FUKUOKA_CITY, "rain") == set()


def test_failing_feed_makes_the_state_old(world: World) -> None:
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    good = world.clock.now
    world.jma.broken = {"extra"}
    for _ in range(6):
        assert not world.poll(minutes=1).ok
    fresh = judge(world.state, world.store.journal, world.clock.now)
    assert fresh.problem is Problem.POLL_OLD
    assert fresh.checked_at == good
    assert sum(day.failed for day in world.store.journal.days.values()) == 6


def test_frozen_feed_is_noticed_although_every_poll_works(world: World) -> None:
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    for _ in range(40):
        assert world.poll(minutes=1).ok
    fresh = judge(world.state, world.store.journal, world.clock.now)
    assert fresh.problem is Problem.SOURCE_OLD
    assert fresh.checked_at == world.state.aggregate_at


def test_telegram_that_cannot_be_downloaded(world: World) -> None:
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    good = world.clock.now
    world.clock.forward(minutes=1)
    world.jma.publish(NOON)
    world.jma.broken = {"VPWW58"}
    for _ in range(9):
        assert not world.poller().poll().ok
        world.clock.forward(minutes=1)
    # The page is not called up to date while something is known to be missing.
    assert world.store.journal.last_ok_at == good
    world.clock.forward(minutes=1)
    assert world.poller().poll().ok
    entry = world.state.areas[FUKUOKA_CITY]["wind"]
    assert (entry.is_known, entry.reason) == (False, Reason.UNREADABLE)
    assert world.state.areas[FUKUOKA_CITY]["wave"].is_known


def test_download_works_at_the_second_attempt(world: World) -> None:
    world.poll()
    world.jma.publish(NOON)
    world.jma.broken = {"VPWW58"}
    assert not world.poll(minutes=1).ok
    world.jma.broken = set()
    assert world.poll(minutes=1).applied == 1


@pytest.mark.parametrize(
    "xml", [b"<html>error</html>", edit(read(NOON), ReportDateTime="yesterday")]
)
def test_unreadable_telegram_makes_its_family_unknown(world: World, xml: bytes) -> None:
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    world.clock.forward(minutes=10)
    world.jma.publish(NOON, xml)
    assert world.poller().poll().ok
    assert world.state.areas[FUKUOKA_CITY]["wind"].reason is Reason.UNREADABLE
    assert world.archive.kept[NOON.split("/")[1]] == xml


def test_after_a_long_pause_the_long_feed_closes_the_gap(world: World) -> None:
    long_ago(world)
    world.poll()
    world.jma.publish(NOON, at=world.clock.now + timedelta(minutes=5))
    world.clock.forward(hours=3)
    # By now the short feed has forgotten it.
    world.jma.feeds[jma.EXTRA] = []
    world.jma.publish(WAVES)
    world.poll()
    assert codes(world.state, FUKUOKA_CITY, "wind") == {"13"}
    assert codes(world.state, FUKUOKA_CITY, "wave") == {"16"}
    assert sum(day.missed for day in world.store.journal.days.values()) == 179


def test_flood_telegram_for_our_river(world: World) -> None:
    world.poll()
    world.jma.publish(ONGA)
    world.jma.publish("flood/20260403055415_0_VXKO50_100000")
    assert world.poll(minutes=1).applied == 1
    assert [r.name for r in world.state.rivers_of("4020500")] == ["遠賀川上流部"]


def test_unreadable_flood_telegram_ends_the_all_clear(world: World) -> None:
    long_ago(world)
    world.poll()
    assert judge(world.state, world.store.journal, world.clock.now).floods_known
    world.jma.publish(ONGA, "<x>福岡県</x>".encode())
    world.poll(minutes=1)
    assert not judge(world.state, world.store.journal, world.clock.now).floods_known


def test_comparison_with_the_page_of_jma(world: World) -> None:
    world.jma.page = json.loads((FIXTURES / "aggregate/page_400000.json").read_text())
    world.jma.publish(NOON)
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    check = world.store.journal.check
    assert check is not None
    assert (check.compared, check.mismatches) == (12, ())


def test_difference_counts_only_if_it_lasts(world: World) -> None:
    page = json.loads((FIXTURES / "aggregate/page_400000.json").read_text())
    good = json.dumps(page)
    for report in page:
        for item in report["warning"]["class20Items"]:
            if item["areaCode"] == FUKUOKA_CITY and item["kinds"][0].get("code") == "13":
                item["kinds"][0]["code"] = "02"
    world.jma.page = page
    world.jma.publish(AGGREGATE, feed=jma.REGULAR)
    world.poll()
    journal = world.store.journal
    assert journal.check is None
    assert journal.suspected is not None
    world.poll(minutes=1)
    assert journal.check is not None
    (mismatch,) = world.store.journal.check.mismatches  # type: ignore[union-attr]
    assert (mismatch.municipality, mismatch.only_here, mismatch.only_page) == (
        FUKUOKA_CITY,
        ("13",),
        ("02",),
    )
    assert sum(day.mismatches for day in journal.days.values()) == 1

    world.jma.page = json.loads(good)
    world.clock.forward(minutes=10)
    world.jma.publish(
        "20270101045104_0_VPWS50_010000",
        edit(read(AGGREGATE), ReportDateTime="2027-01-01T13:50:00+09:00"),
        feed=jma.REGULAR,
    )
    world.poller().poll()
    assert world.store.journal.check.mismatches == ()  # type: ignore[union-attr]


def test_the_same_aggregate_is_downloaded_once(world: World) -> None:
    world.jma.publish(AGGREGATE, feed=jma.REGULAR, at=datetime(2027, 1, 1, 4, 41, 4, tzinfo=UTC))
    world.poll()
    for _ in range(15):  # the next one is late
        world.poll(minutes=1)
    assert sum("VPWS50" in url for url in world.jma.fetched) == 1
