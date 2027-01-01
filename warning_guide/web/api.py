"""The JSON interface. Names and codes are JMA's own; the explanations are only on the pages."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from http import HTTPStatus
from typing import Any, Final

from starlette.responses import JSONResponse, Response

from .. import freshness as fresh
from ..jma import TELEGRAMS
from ..journal import JST, Journal
from ..municipalities import Municipality
from ..state import State
from ..view import situation
from . import statistics

SOURCE: Final = {
    "name": "気象庁ホームページ",
    "url": "https://www.jma.go.jp/",
    "note": "気象庁が発表した警報・注意報を転載し、編集しています。",
}
NOTE: Final = (
    "Warnings are issued by the Japan Meteorological Agency and are not evacuation orders. "
    "Evacuation orders come from the municipality and are not part of this data."
)


def answer(body: Mapping[str, Any], status: int = HTTPStatus.OK, cache: int = 0) -> Response:
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": f"max-age={cache}" if cache else "no-cache",
    }
    if status == HTTPStatus.SERVICE_UNAVAILABLE:
        headers["Retry-After"] = "60"
    return JSONResponse(dict(body), status, headers)


def freshness(found: fresh.Freshness) -> dict[str, Any]:
    return {
        "current": found.is_current,
        "problem": found.problem,
        "checked_at": _time(found.checked_at),
    }


def municipality_list(places: Mapping[str, Municipality], base: str) -> dict[str, Any]:
    return {
        "municipalities": [
            {
                "code": place.code,
                "name": {"ja": place.ja, "kana": place.kana, "zh": place.zh, "en": place.en},
                "url": f"{base}/api/v1/municipalities/{place.code}",
            }
            for place in places.values()
        ]
    }


def municipality(
    place: Municipality, state: State, found: fresh.Freshness, replay: Mapping[str, str] | None
) -> dict[str, Any]:
    now = situation(state, found, place.code)
    body: dict[str, Any] = {
        "municipality": {"code": place.code, "name": place.ja},
        **freshness(found),
        # If "current" is false, this is what was in force at "checked_at".
        "warnings": [
            {
                "family": item.family,
                "code": item.kind.code,
                "name": item.kind.name,
                "level": item.kind.level,
                "tier": item.kind.tier.name.lower(),
                "status": item.status,
                "river": item.river or None,
                "issued_at": _time(item.issued_at),
                "expected": [
                    {"level": e.level, "from": _time(e.start), "to": _time(e.end)}
                    for e in item.expected
                ],
                "is_evacuation_order": False,
                "source": None if replay else f"{TELEGRAMS}{item.source}.xml",
            }
            for item in now.items
        ],
        # Families about which nothing can be said at the moment. They are not "no warning".
        "unknown": [family for families in now.unknown.values() for family in families]
        + ([] if now.floods_known else ["flood"]),
        "note": NOTE,
        "source": SOURCE,
    }
    if replay:
        body["replay"] = replay["en"]
    return body


def status(state: State, journal: Journal, found: fresh.Freshness) -> dict[str, Any]:
    check = journal.check
    return {
        **freshness(found),
        "aggregate_at": _time(state.aggregate_at),
        "delay_seconds": {
            name: {
                "count": figures.count,
                "median": figures.median,
                "p90": figures.p90,
                "max": figures.maximum,
            }
            for name, figures in statistics.delays(journal).items()
        },
        "comparison": check
        and {
            "at": _time(check.at),
            "compared": check.compared,
            "unknown": check.unknown,
            "mismatches": [
                {
                    "municipality": mismatch.municipality,
                    "only_here": list(mismatch.only_here),
                    "only_jma_page": list(mismatch.only_page),
                }
                for mismatch in check.mismatches
            ],
        },
        "days": {
            day: {
                "polls": counts.polls,
                "failed": counts.failed,
                "missed": counts.missed,
                "corrected": counts.corrected,
                "comparisons": counts.checks,
                "mismatches": counts.mismatches,
            }
            for day, counts in sorted(journal.days.items())
        },
    }


def _time(moment: datetime | None) -> str | None:
    return moment.astimezone(JST).isoformat(timespec="seconds") if moment else None
