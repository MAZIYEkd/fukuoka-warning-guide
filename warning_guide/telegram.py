"""Turns a JMA telegram (XML) into the few facts this service needs.

Nothing here knows about Fukuoka: the same parser is run over the whole country by
tools/replay.py to check it against JMA's own page.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from . import codes

REPORT: Final = "{http://xml.kishou.go.jp/jmaxml1/}"
HEAD: Final = "{http://xml.kishou.go.jp/jmaxml1/informationBasis1/}"
BODY: Final = "{http://xml.kishou.go.jp/jmaxml1/body/meteorology1/}"

MUNICIPALITIES: Final = "気象警報・注意報（市町村等）"
NONE_IN_FORCE: Final = "発表警報・注意報はなし"
LIFTED: Final = "解除"

ID_PATTERN = re.compile(r"^\d{14}_\d+_(?P<type>[A-Z]{4}\d\d)_(?P<area>\d+)$")
DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?)?$")


class TelegramError(ValueError):
    """The telegram does not look the way the published format says it should."""


@dataclass(frozen=True, slots=True)
class Expected:
    """When the danger is forecast to reach a level. Landslide and storm surge telegrams say so."""

    level: int
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class ActiveKind:
    code: str
    name: str
    status: str
    expected: tuple[Expected, ...] = ()


@dataclass(frozen=True, slots=True)
class River:
    code: str
    name: str
    kind: ActiveKind | None
    municipalities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Telegram:
    id: str
    type: str
    office_area: str
    status: str
    info_type: str
    title: str
    office: str
    report_at: datetime
    control_at: datetime
    serial: int
    # Municipality code to the kinds in force there. A municipality with an empty tuple is
    # explicitly reported as having none; one that is missing is not covered by the telegram.
    areas: dict[str, tuple[ActiveKind, ...]]
    rivers: tuple[River, ...]

    @property
    def is_live(self) -> bool:
        """False for training (訓練) and test (試験) telegrams, which must never be shown."""
        return self.status == "通常"

    @property
    def is_cancellation(self) -> bool:
        return self.info_type == "取消"

    @property
    def order(self) -> tuple[datetime, int, datetime]:
        """Sort key. A correction keeps the report time, so the sending time breaks the tie."""
        return (self.report_at, self.serial, self.control_at)


def type_and_area(telegram_id: str) -> tuple[str, str]:
    match = ID_PATTERN.match(telegram_id)
    if not match:
        raise TelegramError(f"unexpected telegram id {telegram_id!r}")
    return match["type"], match["area"]


def parse(telegram_id: str, xml: bytes) -> Telegram:
    telegram_type, office_area = type_and_area(telegram_id)
    try:
        root = ET.fromstring(xml)  # noqa: S314 - JMA over TLS; expat limits entity expansion
    except ET.ParseError as error:
        raise TelegramError(f"{telegram_id}: not XML: {error}") from error

    head = root.find(f"{HEAD}Head")
    if head is None:
        raise TelegramError(f"{telegram_id}: no Head")
    info_type = _text(head, f"{HEAD}InfoType", telegram_id)
    if info_type not in ("発表", "訂正", "遅延", "取消"):
        raise TelegramError(f"{telegram_id}: unknown InfoType {info_type!r}")
    body = root.find(f"{BODY}Body")

    areas: dict[str, tuple[ActiveKind, ...]] = {}
    rivers: tuple[River, ...] = ()
    if telegram_type.startswith("VXKO"):
        rivers = _rivers(telegram_id, head, body)
    elif info_type != "取消":
        if body is None:
            raise TelegramError(f"{telegram_id}: no Body")
        areas = _municipalities(telegram_id, body)

    return Telegram(
        id=telegram_id,
        type=telegram_type,
        office_area=office_area,
        status=_text(root, f"{REPORT}Control/{REPORT}Status", telegram_id),
        info_type=info_type,
        title=_text(head, f"{HEAD}Title", telegram_id),
        office=_text(root, f"{REPORT}Control/{REPORT}EditorialOffice", telegram_id),
        report_at=_time(_text(head, f"{HEAD}ReportDateTime", telegram_id)),
        control_at=_time(_text(root, f"{REPORT}Control/{REPORT}DateTime", telegram_id)),
        serial=int((head.findtext(f"{HEAD}Serial") or "").strip() or 0),
        areas=areas,
        rivers=rivers,
    )


def _municipalities(telegram_id: str, body: ET.Element) -> dict[str, tuple[ActiveKind, ...]]:
    section = next(
        (w for w in body.iter(f"{BODY}Warning") if w.get("type") == MUNICIPALITIES), None
    )
    if section is None:
        raise TelegramError(f"{telegram_id}: no section for municipalities")
    areas = {}
    for item in section.iter(f"{BODY}Item"):
        area = _text(item, f"{BODY}Area/{BODY}Code", telegram_id)
        kinds = item.findall(f"{BODY}Kind")
        if not kinds:
            raise TelegramError(f"{telegram_id}: {area} has no Kind")
        active = (_active_kind(telegram_id, kind) for kind in kinds)
        areas[area] = tuple(kind for kind in active if kind)
    if not areas:
        raise TelegramError(f"{telegram_id}: no municipalities")
    return areas


def _active_kind(telegram_id: str, kind: ET.Element) -> ActiveKind | None:
    status = _text(kind, f"{BODY}Status", telegram_id)
    code = (kind.findtext(f"{BODY}Code") or "").strip()
    if status in (NONE_IN_FORCE, LIFTED):
        return None
    if not code:
        raise TelegramError(f"{telegram_id}: status {status!r} without a code")
    # The aggregate telegram also has a DateTime per kind, labelled as the issue time. It is not
    # used: for storm and gale kinds it repeats the time of the aggregate itself.
    return ActiveKind(
        code=code,
        name=_text(kind, f"{BODY}Name", telegram_id),
        status=status,
        expected=_expected(kind),
    )


def _expected(kind: ET.Element) -> tuple[Expected, ...]:
    """One period per level, from the first start to the last end over all parts of the area."""
    spans: dict[int, list[tuple[datetime, datetime]]] = {}
    for part in kind.iter():
        criteria = part.findtext(f"{BODY}CriteriaClass/{BODY}Code")
        start = part.findtext(f"{BODY}Time")
        duration = DURATION.match(part.findtext(f"{BODY}Duration") or "")
        if criteria and start and duration:
            days, hours, minutes = (int(number or 0) for number in duration.groups())
            begin = _time(start)
            end = begin + timedelta(days=days, hours=hours, minutes=minutes)
            # 41 stands for "equivalent to Level 4", 51 for Level 5.
            spans.setdefault(int(criteria[0]), []).append((begin, end))
    return tuple(
        Expected(level, min(start for start, _ in parts), max(end for _, end in parts))
        for level, parts in sorted(spans.items())
    )


def _rivers(telegram_id: str, head: ET.Element, body: ET.Element | None) -> tuple[River, ...]:
    section = next(
        (
            i
            for i in head.iter(f"{HEAD}Information")
            if i.get("type") == "指定河川洪水予報（予報区域）"
        ),
        None,
    )
    if section is None:
        event = (head.findtext(f"{HEAD}EventID") or "").strip()
        if head.findtext(f"{HEAD}InfoType") == "取消" and event:
            # A cancellation may come without details; the event id is the code of the river.
            return (River(code=event, name="", kind=None, municipalities=()),)
        raise TelegramError(f"{telegram_id}: no forecast section of a river")
    # The telegram itself lists the municipalities that the water could reach, so the river
    # table, which JMA replaces from time to time (next on 9 February 2027), is not needed.
    cities = () if body is None else {c.text or "" for c in body.iter(f"{BODY}CityCode")}
    municipalities = tuple(sorted(c.strip() for c in cities if c.strip()))
    rivers = []
    for item in section.iter(f"{HEAD}Item"):
        code = _text(item, f"{HEAD}Kind/{HEAD}Code", telegram_id)
        name = _text(item, f"{HEAD}Kind/{HEAD}Name", telegram_id)
        kind = None
        if code != codes.FLOOD_LIFTED_CODE:
            condition = item.findtext(f"{HEAD}Kind/{HEAD}Condition") or ""
            kind = ActiveKind(code=code, name=name, status=condition.strip())
        for area in item.iter(f"{HEAD}Area"):
            rivers.append(
                River(
                    code=_text(area, f"{HEAD}Code", telegram_id),
                    name=_text(area, f"{HEAD}Name", telegram_id),
                    kind=kind,
                    municipalities=municipalities,
                )
            )
    if not rivers:
        raise TelegramError(f"{telegram_id}: no river")
    return tuple(rivers)


def _text(element: ET.Element, path: str, telegram_id: str) -> str:
    text = (element.findtext(path) or "").strip()
    if not text:
        raise TelegramError(f"{telegram_id}: {path.rsplit('}', 1)[-1]} is missing")
    return text


def _time(text: str) -> datetime:
    value = datetime.fromisoformat(text.strip())
    if value.tzinfo is None:
        raise TelegramError(f"time without a zone: {text!r}")
    return value
