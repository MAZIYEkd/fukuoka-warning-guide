"""Builds warning_guide/data/municipalities.json from JMA's own tables.

    uv run python tools/build_areas.py

Names, readings and regions come from the area table of JMA's warning page, the Chinese names from
the city table of JMA's multilingual site, and the links from tools/official_sites.tsv. Run it
again when a municipality merges; the tests then say which texts are missing.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

AREA = "https://www.jma.go.jp/bosai/common/const/area.json"
CHINESE = "https://www.data.jma.go.jp/multi/data/dictionary/city.json"
OFFICE = "400000"
ROOT = Path(__file__).parent.parent

# The multilingual table lists the wards of the two big cities, and adds the prefecture to names
# that exist elsewhere in Japan. Neither is wanted here.
CHINESE_FIXES = {
    "4010000": "北九州市",
    "4013000": "福冈市",
    "4022300": "古贺市",
    "4054400": "广川町",
    "4060500": "川崎町",
}


def main() -> None:
    area = httpx.get(AREA).raise_for_status().json()
    chinese = httpx.get(CHINESE).raise_for_status().json()
    sites = {}
    for line in (ROOT / "tools/official_sites.tsv").read_text().splitlines():
        if not line.startswith("#"):
            name, url = line.split("\t")
            sites[name] = url

    municipalities = {}
    for class10 in area["offices"][OFFICE]["children"]:
        for class15 in area["class10s"][class10]["children"]:
            for code in area["class15s"][class15]["children"]:
                entry = area["class20s"][code]
                municipalities[code] = {
                    "ja": entry["name"],
                    "kana": entry["kana"],
                    "en": entry["enName"],
                    "zh": CHINESE_FIXES.get(code) or chinese[code]["chinese_zs"],
                    "region": class10,
                    "office": OFFICE,
                    "site": sites.pop(entry["name"]),
                }
    if sites:
        raise SystemExit(f"links without a municipality: {sites}")
    path = ROOT / "warning_guide/data/municipalities.json"
    path.write_text(json.dumps(municipalities, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(municipalities)} municipalities")


if __name__ == "__main__":
    main()
