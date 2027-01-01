"""Data of the page that explains the levels."""

from __future__ import annotations

from typing import Final

from ..codes import KINDS, LEVEL_HAZARDS, Kind, Tier

LEVELS: Final = (5, 4, 3, 2)
HAZARDS: Final = ("flood", "rain", "landslide", "tide")

# Old and new names from pages 1 and 4 of
# https://www.jma.go.jp/jma/kishou/know/bosai/keiho-update2026/pdf/outline_info2026.pdf
RENAMED: Final[tuple[tuple[str, tuple[str, int]], ...]] = (
    ("氾濫発生情報", ("flood", 5)),
    ("氾濫危険情報", ("flood", 4)),
    ("氾濫警戒情報", ("flood", 3)),
    ("氾濫注意情報", ("flood", 2)),
    ("大雨特別警報（浸水害）", ("rain", 5)),
    ("大雨警報（浸水害）", ("rain", 3)),
    ("大雨注意報", ("rain", 2)),
    ("大雨特別警報（土砂災害）", ("landslide", 5)),
    ("土砂災害警戒情報", ("landslide", 4)),
    ("大雨警報（土砂災害）", ("landslide", 3)),
    ("高潮氾濫発生情報", ("tide", 5)),
    ("高潮特別警報、高潮警報", ("tide", 4)),
    ("高潮注意報（警報に切り替える可能性が高いもの）", ("tide", 3)),
    ("高潮注意報", ("tide", 2)),
)


def level_kind(hazard: str, level: int) -> Kind:
    return next(
        kind for kind in KINDS.values() if kind.hazard == hazard and kind.tier == level * 10
    )


def kinds_without_level() -> list[Kind]:
    kinds = [kind for kind in KINDS.values() if kind.hazard not in LEVEL_HAZARDS]
    return [kind for kind in kinds if kind.tier > Tier.ADVISORY] + [
        kind for kind in kinds if kind.tier == Tier.ADVISORY
    ]
