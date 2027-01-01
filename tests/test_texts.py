from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest

from warning_guide import municipalities, texts
from warning_guide.codes import (
    FAMILIES,
    FAMILY_BY_CODE,
    KINDS,
    LEVEL_HAZARDS,
    UNKNOWN_HAZARD,
    Tier,
    kind_of,
)

LANGUAGES = [texts.load(language) for language in texts.LANGUAGES]
KANJI = re.compile(r"[\u3400-\u9fff々]")


def strings(data: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(data, dict):
        for key, value in data.items():
            yield from strings(value, f"{path}/{key}")
    elif isinstance(data, list):
        for number, value in enumerate(data):
            yield from strings(value, f"{path}/{number}")
    else:
        yield path, data


def test_all_languages_have_the_same_texts() -> None:
    optional = re.compile(r"^/(names|rivers|river_parts)/")
    sets = [{path for path, _ in strings(t.data) if not optional.match(path)} for t in LANGUAGES]
    assert sets[0] == sets[1] == sets[2] == sets[3]


def test_all_languages_use_the_same_values() -> None:
    japanese = {p: set(texts.VALUE.findall(s)) for p, s in strings(LANGUAGES[0].data)}
    for t in LANGUAGES[1:]:
        for path, text in strings(t.data):
            if path in japanese:
                assert set(texts.VALUE.findall(text)) == japanese[path], (t.language, path)


@pytest.mark.parametrize("t", LANGUAGES, ids=texts.LANGUAGES)
def test_every_code_has_a_name_and_an_explanation(t: texts.Texts) -> None:
    for kind in KINDS.values():
        assert t.kind_name(kind)
        if kind.level:
            assert t(f"about/{kind.hazard}")
            assert t(f"advice/{kind.hazard}")
            assert t(f"levels/{kind.level}/situation")
            assert t(f"levels/{kind.level}/official")
            assert t(f"levels/{kind.level}/order")
            assert t.actions(kind.level)
        else:
            assert t(f"kinds/{kind.hazard}.{int(kind.tier)}/meaning")
            assert t(f"kinds/{kind.hazard}.{int(kind.tier)}/action")
    for family in FAMILIES:
        assert t(f"families/{family}")


@pytest.mark.parametrize("t", LANGUAGES[1:], ids=texts.LANGUAGES[1:])
def test_names_of_different_kinds_differ(t: texts.Texts) -> None:
    kinds = {(kind.hazard, kind.tier): kind for kind in KINDS.values()}
    assert len({t.kind_name(kind) for kind in kinds.values()}) == len(kinds)


def test_names_carry_the_level() -> None:
    for kind in KINDS.values():
        level = re.search(r"レベル([２-５])", kind.name)
        assert (int(level[1]) if level else None) == kind.level
        assert (kind.hazard in LEVEL_HAZARDS) == (level is not None)


def test_easy_japanese_has_a_reading_for_every_kanji() -> None:
    easy = texts.load("easy")
    for path, text in strings(easy.data):
        if path.startswith(("/rivers/", "/river_parts/")):
            continue
        bare = texts.READING.sub("", text)
        assert not KANJI.search(bare), (path, bare)
    for path, text in strings(easy.data):
        for _, reading in texts.READING.findall(text):
            assert re.fullmatch(r"[ぁ-んー]+", reading), (path, reading)
    for place in municipalities.load().values():
        assert not KANJI.search(texts.READING.sub("", easy.city(place)))


@pytest.mark.parametrize("t", LANGUAGES, ids=texts.LANGUAGES)
def test_markup_is_complete(t: texts.Texts) -> None:
    for path, text in strings(t.data):
        rest = texts.VALUE.sub("", texts.READING.sub("", text))
        assert "{" not in rest, path
        assert "}" not in rest, path


# Phrases that order an evacuation or claim that somebody else has done so. JMA's own short
# descriptions of a level ("危険な場所から全員避難") are allowed: they are marked as such.
ORDERS = {
    "ja": (
        r"避難(して|を開始して|を始めて)ください|直ちに避難|避難命令"
        r"|避難指示が(出ました|出ています|発令されました)|避難所[がは](開いています|開設)"
    ),
    "easy": r"逃げてください|避難指示が(出ました|出ています)|避難所が開いています",
    "zh": (
        r"请(立即|马上|立刻)?(避难|撤离|疏散)|疏散令"
        r"|(?<!是否)已经?发布避难指示|避难所已经?开放"
    ),
    "en": (
        r"(?i)\b(you must|you should|please) (evacuate|leave)|evacuate (now|immediately)"
        r"|evacuation (order|instruction) has been issued|shelters? (is|are) open"
    ),
}
ALLOWED = {
    # JMA's own words: decide for yourself, without waiting for the municipality.
    "ja": ["自分の判断で避難してください"],
    "easy": [
        "自分で決めて早く逃げてください",
        # Explains what an evacuation instruction is.
        "「危ない場所から逃げてください」と知らせるもの",
    ],
    "zh": [],
    "en": ["does not know whether any shelter is open"],
}


@pytest.mark.parametrize("t", LANGUAGES, ids=texts.LANGUAGES)
def test_no_text_reads_like_an_evacuation_order(t: texts.Texts) -> None:
    for path, text in strings(t.data):
        bare = t.strip(text)
        for phrase in ALLOWED[t.language]:
            bare = bare.replace(phrase, "")
        found = re.search(ORDERS[t.language], bare)
        assert not found, (path, found)


def test_service_names_do_not_use_the_name_of_the_agency() -> None:
    for t in LANGUAGES:
        assert not re.search(r"気象庁|气象厅|JMA|Meteorological", t.raw("ui/site"))


@pytest.mark.parametrize("t", LANGUAGES, ids=texts.LANGUAGES)
def test_footer_says_whose_information_it_is(t: texts.Texts) -> None:
    words = {"ja": "気象庁", "easy": "気象庁", "zh": "气象厅", "en": "Meteorological Agency"}
    assert words[t.language] in t.strip(t.raw("ui/footer_source"))


def test_unknown_code_still_shows_how_serious_it_is() -> None:
    new = kind_of("rain", "99", "レベル４新大雨危険警報")
    assert (new.hazard, new.level) == ("rain", 4)
    other = kind_of("other", "98", "砂じん警報")
    assert (other.hazard, other.tier, other.level) == (UNKNOWN_HAZARD, Tier.WARNING, None)
    assert texts.load("en").kind_name(other) == "砂じん警報"


def test_codes_of_the_aggregate_belong_to_one_family() -> None:
    codes = [code for family, code in KINDS if family != "flood"]
    assert len(codes) == len(set(codes)) == len(FAMILY_BY_CODE)


@pytest.mark.parametrize(
    ("header", "language"),
    [
        ("ja,en-US;q=0.9", "ja"),
        ("zh-CN,zh;q=0.9,en;q=0.8", "zh"),
        ("en-GB", "en"),
        ("vi-VN,vi;q=0.9,ja;q=0.5,en;q=0.7", "en"),
        ("ko-KR", "en"),
        ("en;q=0,ja", "ja"),
        ("*", "ja"),
        ("", "ja"),
        ("en;q=abc;;,,", "en"),
    ],
)
def test_language_of_the_browser(header: str, language: str) -> None:
    assert texts.preferred(header) == language


def test_values_are_escaped() -> None:
    html = texts.load("en").html("{name} & {name}", name="<b>{x|y}</b>")
    assert str(html).startswith("&lt;b&gt;<ruby>x")
    assert "<b>" not in html


def test_times() -> None:
    now = datetime.fromisoformat("2027-01-01T14:00:00+09:00")
    moment = datetime.fromisoformat("2026-12-31T20:05:00+00:00")
    before = datetime.fromisoformat("2026-12-31T14:59:00+00:00")
    ja, easy, zh, en = LANGUAGES
    assert ja.time(moment, now) == "1月1日5時05分"
    assert ja.time(before, now) == "2026年12月31日23時59分"
    assert easy.time(moment, now) == "1{月|がつ}{1日|ついたち} 05:05"
    assert zh.time(moment, now) == "1月1日05:05"
    assert en.time(before, now) == "23:59 on 31 December 2026"


def test_names_of_rivers() -> None:
    assert texts.load("en").river("遠賀川上流部") == "Onga River, upper reaches"
    assert texts.load("zh").river("御笠川水系御笠川") == "御笠川"
    assert texts.load("ja").river("遠賀川上流部") == "遠賀川上流部"
    assert texts.load("en").river("知らない川") == "知らない川"
