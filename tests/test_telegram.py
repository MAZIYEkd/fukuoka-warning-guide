from __future__ import annotations

from datetime import datetime

import pytest

from warning_guide import jma
from warning_guide.codes import FAMILY_BY_TYPE
from warning_guide.telegram import TelegramError, parse

from .conftest import FIXTURES, FUKUOKA_CITY, YOKOHAMA, edit, load, read

LIVE_STORM = "fukuoka/20270101024947_0_VPWW58_400000"


@pytest.mark.parametrize(
    ("path", "municipality", "code", "name"),
    [
        ("yokohama/20260217002808_0_VPWW55_140000", YOKOHAMA, "43", "レベル４大雨危険警報"),
        ("yokohama/20260217002808_0_VPWW56_140000", YOKOHAMA, "49", "レベル４土砂災害危険警報"),
        ("yokohama/20260216015902_0_VPWW57_140000", YOKOHAMA, "48", "レベル４高潮危険警報"),
        ("fukuoka/20261231211538_0_VPWW58_400000", FUKUOKA_CITY, "02", "暴風雪警報"),
        ("fukuoka/20261231094649_0_VPWW59_400000", FUKUOKA_CITY, "16", "波浪注意報"),
        ("fukuoka/20261227011544_0_VPWW60_400000", "4020300", "12", "大雪注意報"),
        ("fukuoka/20261227011544_0_VPWW61_400000", "4020300", "26", "着雪注意報"),
    ],
)
def test_every_type_of_warning_telegram(path: str, municipality: str, code: str, name: str) -> None:
    telegram = load(path)
    assert telegram.type in FAMILY_BY_TYPE
    assert telegram.is_live
    assert [(kind.code, kind.name) for kind in telegram.areas[municipality]] == [(code, name)]


def test_complete_live_telegram() -> None:
    telegram = load(LIVE_STORM)
    assert len(telegram.areas) == 60
    assert telegram.office == "福岡管区気象台"
    assert telegram.report_at == datetime.fromisoformat("2027-01-01T11:49:00+09:00")
    assert [kind.status for kind in telegram.areas[FUKUOKA_CITY]] == ["警報から注意報"]
    # Inland: listed, but explicitly without a warning.
    assert telegram.areas["4020300"] == ()


def test_lifted_warning_is_not_in_force() -> None:
    assert set(load("fukuoka/20261227064218_0_VPWW60_400000").areas.values()) == {()}


def test_expected_time_of_a_level() -> None:
    (kind,) = load("yokohama/20260216015902_0_VPWW57_140000").areas[YOKOHAMA]
    (expected,) = kind.expected
    assert expected.level == 4
    assert expected.start == datetime.fromisoformat("2026-02-16T06:00:00+09:00")
    assert expected.end == datetime.fromisoformat("2026-02-16T09:00:00+09:00")


def test_flood_telegram_names_the_municipalities() -> None:
    telegram = load("flood/20250514004000_0_VXKO50_400000")
    (river,) = telegram.rivers
    assert river.name == "遠賀川上流部"
    assert river.kind is not None
    assert (river.kind.code, river.kind.name) == ("20", "レベル２氾濫注意報")
    assert "4020500" in river.municipalities  # 飯塚市
    assert telegram.areas == {}


def test_code_10_lifts_a_flood_advisory() -> None:
    (river,) = load("flood/20260403091312_0_VXKO50_100000").rivers
    assert river.kind is None


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("test/20260402045223_0_VPWW55_400000", "試験"),
        ("flood/20260403085914_0_VXKO50_100000", "訓練"),
    ],
)
def test_test_and_training_telegrams_are_not_live(path: str, status: str) -> None:
    telegram = load(path)
    assert telegram.status == status
    assert not telegram.is_live


def test_aggregate_covers_all_families() -> None:
    telegram = load("aggregate/20270101044104_0_VPWS50_010000")
    assert {kind.code for kind in telegram.areas[FUKUOKA_CITY]} == {"13", "16"}


@pytest.mark.parametrize(
    "xml",
    [
        b"<html>503</html>",
        b"not xml",
        read(LIVE_STORM)[:5000],
        read(LIVE_STORM).replace("気象警報・注意報（市町村等）".encode(), b"?"),
        edit(read(LIVE_STORM), InfoType="その他"),
        edit(read(LIVE_STORM), ReportDateTime="2027-01-01T11:49:00"),
    ],
)
def test_anything_unexpected_is_an_error(xml: bytes) -> None:
    with pytest.raises((TelegramError, ValueError)):
        parse(LIVE_STORM.split("/")[-1], xml)


def test_all_fixtures_can_be_read() -> None:
    paths = [p for p in FIXTURES.glob("*/*.xml") if p.parent.name != "feed"]
    assert len(paths) > 30
    for path in paths:
        telegram = parse(path.stem, path.read_bytes())
        assert telegram.areas or telegram.rivers


def test_feed() -> None:
    feed = jma.parse_feed((FIXTURES / "feed/extra.xml").read_bytes())
    assert len(feed.entries) == 7
    assert feed.entries[0].id == "20270101041213_0_VPWW54_020000"
    assert feed.entries[0].updated == datetime.fromisoformat("2027-01-01T04:12:11Z")


def test_client_only_downloads_from_jma() -> None:
    with pytest.raises(ValueError, match="not a telegram"):
        jma.JmaClient().telegram("https://example.com/20270101024947_0_VPWW58_400000.xml")
