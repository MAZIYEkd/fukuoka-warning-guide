"""Warning codes of the system in use since 29 May 2026.

The code, name and level of every kind were taken from the table in JMA's own warning page
(https://www.jma.go.jp/bosai/warning/) and checked against the sample telegrams at
https://www.jma.go.jp/jma/kishou/know/bosai/keiho-update2026/tech-info/index.html

Flood telegrams use a separate table. The numbers overlap: 10 is "Level 2 heavy rain advisory"
in VPWW55 but "flood advisory lifted" in VXKO, and 20 is dense fog in VPWW61 but a flood
advisory in VXKO. A code therefore only means something together with its family.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum


class Tier(IntEnum):
    """How serious a warning is. The numbers are the ones JMA's page uses for its colours."""

    ADVISORY = 20
    WARNING = 30
    URGENT = 40
    EMERGENCY = 50


@dataclass(frozen=True, slots=True)
class Kind:
    code: str
    name: str
    hazard: str
    tier: Tier

    @property
    def level(self) -> int | None:
        """Alert level 2 to 5, or None for the hazards outside the five-level system."""
        if self.hazard not in LEVEL_HAZARDS:
            return None
        return int(self.tier) // 10


# Only these four hazards carry an alert level. A storm warning is shown in red by JMA, but it
# is not "equivalent to Level 3" (outline_info2026.pdf, page 8).
LEVEL_HAZARDS = frozenset({"rain", "landslide", "tide", "flood"})

# Every warning telegram replaces the state of one family, for each municipality it lists.
FAMILY_BY_TYPE = {
    "VPWW55": "rain",
    "VPWW56": "landslide",
    "VPWW57": "tide",
    "VPWW58": "wind",
    "VPWW59": "wave",
    "VPWW60": "snow",
    "VPWW61": "other",
}
FAMILIES = tuple(FAMILY_BY_TYPE.values())
AGGREGATE_TYPE = "VPWS50"
FLOOD_TYPES = tuple(f"VXKO{number}" for number in range(50, 90))


def _table(family: str, rows: str) -> dict[tuple[str, str], Kind]:
    table = {}
    for row in rows.strip().splitlines():
        code, name, hazard, tier = row.split()
        table[family, code] = Kind(code, name, hazard, Tier[tier])
    return table


KINDS: dict[tuple[str, str], Kind] = {
    **_table(
        "rain",
        """
        33 レベル５大雨特別警報 rain EMERGENCY
        43 レベル４大雨危険警報 rain URGENT
        03 レベル３大雨警報 rain WARNING
        10 レベル２大雨注意報 rain ADVISORY
        """,
    ),
    **_table(
        "landslide",
        """
        39 レベル５土砂災害特別警報 landslide EMERGENCY
        49 レベル４土砂災害危険警報 landslide URGENT
        09 レベル３土砂災害警報 landslide WARNING
        29 レベル２土砂災害注意報 landslide ADVISORY
        """,
    ),
    **_table(
        "tide",
        """
        38 レベル５高潮特別警報 tide EMERGENCY
        48 レベル４高潮危険警報 tide URGENT
        08 レベル３高潮警報 tide WARNING
        19 レベル２高潮注意報 tide ADVISORY
        """,
    ),
    **_table(
        "wind",
        """
        35 暴風特別警報 wind EMERGENCY
        05 暴風警報 wind WARNING
        15 強風注意報 wind ADVISORY
        32 暴風雪特別警報 wind_snow EMERGENCY
        02 暴風雪警報 wind_snow WARNING
        13 風雪注意報 wind_snow ADVISORY
        """,
    ),
    **_table(
        "wave",
        """
        37 波浪特別警報 wave EMERGENCY
        07 波浪警報 wave WARNING
        16 波浪注意報 wave ADVISORY
        """,
    ),
    **_table(
        "snow",
        """
        36 大雪特別警報 snow EMERGENCY
        06 大雪警報 snow WARNING
        12 大雪注意報 snow ADVISORY
        """,
    ),
    **_table(
        "other",
        """
        14 雷注意報 thunder ADVISORY
        17 融雪注意報 snow_melting ADVISORY
        20 濃霧注意報 fog ADVISORY
        21 乾燥注意報 dry ADVISORY
        22 なだれ注意報 avalanche ADVISORY
        23 低温注意報 cold ADVISORY
        24 霜注意報 frost ADVISORY
        25 着氷注意報 ice_accretion ADVISORY
        26 着雪注意報 snow_accretion ADVISORY
        """,
    ),
    **_table(
        "flood",
        """
        53 レベル５氾濫特別警報 flood EMERGENCY
        51 レベル５氾濫特別警報 flood EMERGENCY
        41 レベル４氾濫危険警報 flood URGENT
        40 レベル４氾濫危険警報 flood URGENT
        31 レベル３氾濫警報 flood WARNING
        30 レベル３氾濫警報 flood WARNING
        22 レベル２氾濫注意報 flood ADVISORY
        21 レベル２氾濫注意報 flood ADVISORY
        20 レベル２氾濫注意報 flood ADVISORY
        """,
    ),
}

FLOOD_LIFTED_CODE = "10"
UNKNOWN_HAZARD = "unknown"

FAMILY_BY_CODE = {code: family for family, code in KINDS if family != "flood"}


LEVEL_IN_NAME = re.compile(r"レベル([2-5２-５])")
TIER_IN_NAME = (
    ("特別警報", Tier.EMERGENCY),
    ("危険警報", Tier.URGENT),
    ("警報", Tier.WARNING),
)


def is_known(family: str, code: str) -> bool:
    return (family, code) in KINDS


def kind_of(family: str, code: str, name: str) -> Kind:
    """The kind for a code. For a code that is not in the table, its name has to do.

    JMA may add a code before this table is updated. Dropping it would hide a warning, so the
    name decides how serious it is, and the page says that there is no explanation yet.
    """
    known = KINDS.get((family, code))
    if known:
        return known
    level = LEVEL_IN_NAME.search(name)
    if level and family in LEVEL_HAZARDS:
        return Kind(code, name, family, Tier(int(level[1]) * 10))
    tier = next((tier for word, tier in TIER_IN_NAME if word in name), Tier.ADVISORY)
    return Kind(code, name, UNKNOWN_HAZARD, tier)
