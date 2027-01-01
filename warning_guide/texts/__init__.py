"""The fixed texts of the pages in four languages.

Nothing on the pages is written at run time. Two kinds of markup are allowed in the texts:
`{city}` is a value, and `{漢字|かんじ}` is a word with its reading, used for easy Japanese.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from datetime import datetime
from functools import cache
from importlib.resources import files
from typing import Any, Final

from markupsafe import Markup, escape

from ..codes import UNKNOWN_HAZARD, Kind
from ..journal import JST
from ..municipalities import Municipality

LANGUAGES: Final = ("ja", "easy", "zh", "en")
HTML_LANG: Final = {"ja": "ja", "easy": "ja", "zh": "zh-Hans", "en": "en"}

READING: Final = re.compile(r"\{([^{}|]+)\|([^{}|]+)\}")
VALUE: Final = re.compile(r"\{([a-z_]+)\}")
RIVER_NAME: Final = re.compile(r"^(?:.+水系)?(?P<river>.+?川)(?P<part>[上中下]+流部)?$")

FULL_WIDTH: Final = str.maketrans("12345", "１２３４５")

# Readings of the days of the month that are not "number + nichi".
DAYS: Final = {
    1: "ついたち",
    2: "ふつか",
    3: "みっか",
    4: "よっか",
    5: "いつか",
    6: "むいか",
    7: "なのか",
    8: "ようか",
    9: "ここのか",
    10: "とおか",
    14: "じゅうよっか",
    20: "はつか",
    24: "にじゅうよっか",
}


class Texts:
    def __init__(self, language: str, data: Mapping[str, Any]) -> None:
        self.language = language
        self.html_lang = HTML_LANG[language]
        # Between two sentences that come from different texts.
        self.gap = " " if language == "en" else ""
        self.data = data

    def raw(self, path: str) -> str:
        value: Any = self.data
        for key in path.split("/"):
            value = value[key]
        if not isinstance(value, str):
            raise KeyError(path)
        return value

    def __call__(self, path: str, **values: object) -> Markup:
        """A text as HTML. The path looks like "ui/site" or "levels/4/situation"."""
        return self.html(self.raw(path), **values)

    def html(self, text: str, **values: object) -> Markup:
        ruby = READING.sub(
            r"<ruby>\1<rp>（</rp><rt>\2</rt><rp>）</rp></ruby>",
            str(escape(text)),
        )

        def fill(match: re.Match[str]) -> str:
            value = values[match[1]]
            return str(value) if isinstance(value, Markup) else str(self.html(str(value)))

        return Markup(VALUE.sub(fill, ruby))  # noqa: S704 - both parts are escaped above

    def plain(self, path: str, **values: object) -> str:
        """A text without markup, for titles and feeds."""
        return self.strip(VALUE.sub(lambda match: str(values[match[1]]), self.raw(path)))

    @staticmethod
    def strip(text: str) -> str:
        return READING.sub(r"\1", text)

    def digit(self, level: int) -> str:
        """JMA writes the level in Japanese names with a full-width digit."""
        return str(level).translate(FULL_WIDTH) if self.language == "ja" else str(level)

    def actions(self, level: int) -> list[Markup]:
        return [self.html(text) for text in self.data["levels"][str(level)]["action"]]

    def city(self, municipality: Municipality) -> str:
        if self.language == "easy":
            return f"{{{municipality.ja}|{municipality.kana}}}"
        return {"ja": municipality.ja, "zh": municipality.zh, "en": municipality.en}[self.language]

    def river(self, name: str) -> str:
        """Rivers that are not in the table keep their Japanese name."""
        match = RIVER_NAME.match(name)
        rivers, parts = self.data.get("rivers", {}), self.data.get("river_parts", {})
        if not match or match["river"] not in rivers:
            return name
        river: str = rivers[match["river"]]
        if not match["part"]:
            return river
        return VALUE.sub(lambda _: river, parts[match["part"]]) if match["part"] in parts else name

    def kind_name(self, kind: Kind) -> str:
        names = self.data.get("names")
        if names is None or kind.hazard == UNKNOWN_HAZARD:
            return kind.name
        if kind.level is None:
            name: str = names[f"{kind.hazard}.{int(kind.tier)}"]
            return name
        values = {
            "level": str(kind.level),
            "hazard": self.data["hazards"][kind.hazard],
            "tier": self.data["tiers"][str(int(kind.tier))],
        }
        return VALUE.sub(lambda match: values[match[1]], names["level"])

    def time(self, moment: datetime, now: datetime) -> str:
        """Day and time in Japan. The year is added only if it is not the present one."""
        local = moment.astimezone(JST)
        clock = f"{local:%H:%M}"
        other_year = local.year != now.astimezone(JST).year
        if self.language == "en":
            return f"{clock} on {local.day} {local:%B}" + (f" {local.year}" if other_year else "")
        if self.language == "zh":
            year = f"{local.year}年" if other_year else ""
            return f"{year}{local.month}月{local.day}日{clock}"
        if self.language == "easy":
            year = f"{local.year}{{年|ねん}}" if other_year else ""
            reading = DAYS.get(local.day)
            day = f"{{{local.day}日|{reading}}}" if reading else f"{local.day}{{日|にち}}"
            return f"{year}{local.month}{{月|がつ}}{day} {clock}"
        year = f"{local.year}年" if other_year else ""
        return f"{year}{local.month}月{local.day}日{local.hour}時{local.minute:02d}分"

    def period(self, start: datetime, end: datetime, now: datetime) -> str:
        first, last = start.astimezone(JST), end.astimezone(JST)
        same_day = first.date() == last.date()
        until = f"{last:%H:%M}" if same_day else self.time(end, now)
        if self.language == "en" and same_day:
            return f"{first:%H:%M} to {until} on {first.day} {first:%B}"
        joint = {"ja": "〜", "easy": "〜", "zh": "至", "en": " to "}[self.language]
        if self.language == "ja" and same_day:
            until = f"{last.hour}時{last.minute:02d}分"
        return f"{self.time(start, now)}{joint}{until}"


@cache
def load(language: str) -> Texts:
    if language not in LANGUAGES:
        raise KeyError(language)
    text = files(__package__).joinpath(f"{language}.toml").read_text("utf-8")
    return Texts(language, tomllib.loads(text))


def preferred(accept_language: str) -> str:
    """Picks a page language from the browser's Accept-Language header."""
    choices: list[tuple[float, int, str]] = []
    for position, part in enumerate(accept_language.split(",")):
        tag, _, rest = part.strip().partition(";")
        quality = re.search(r"q=([\d.]+)", rest)
        try:
            weight = float(quality[1]) if quality else 1.0
        except ValueError:
            continue
        language = {"ja": "ja", "zh": "zh", "en": "en"}.get(tag.strip().lower().split("-")[0])
        if language and weight > 0:
            choices.append((-weight, position, language))
    if choices:
        return min(choices)[2]
    # Somebody whose browser asks for neither of the three reads easy Japanese or English. English
    # is the safer guess; the other languages are one tap away.
    return "en" if accept_language.strip() and accept_language.strip() != "*" else "ja"
