"""The municipalities this service covers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from importlib.resources import files


@dataclass(frozen=True, slots=True)
class Municipality:
    code: str
    ja: str
    kana: str
    en: str
    zh: str
    region: str
    office: str
    site: str


@cache
def load() -> dict[str, Municipality]:
    text = files("warning_guide").joinpath("data/municipalities.json").read_text("utf-8")
    return {code: Municipality(code=code, **entry) for code, entry in json.loads(text).items()}


def offices() -> dict[str, str]:
    return {code: municipality.office for code, municipality in load().items()}
