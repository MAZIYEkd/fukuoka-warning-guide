from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import datetime, timedelta
from html.parser import HTMLParser

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from warning_guide import municipalities, replay, texts
from warning_guide.config import Config
from warning_guide.journal import Delay, Journal
from warning_guide.poller import PollResult
from warning_guide.state import Engine, Entry, Reason, State
from warning_guide.telegram import ActiveKind
from warning_guide.web import create_app
from warning_guide.web.access import NotAllowed
from warning_guide.web.app import Reader

from .conftest import FIXTURES, FUKUOKA_CITY, load

AT = datetime.fromisoformat("2026-02-17T09:29:00+09:00")
QUIET = "4020300"  # Kurume, for which the replay has nothing in force
VOID = {"meta", "link", "br", "hr", "img", "input"}
Browse = Callable[..., str]


class Checker(HTMLParser):
    """Checks that every element is closed in the right order and collects the plain text."""

    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in VOID:
            self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag, tag

    def handle_data(self, data: str) -> None:
        if not {"style", "script", "rt", "rp"} & set(self.open):
            self.text.append(data)


def text_of(html: str) -> str:
    checker = Checker()
    checker.feed(html)
    assert checker.open == []
    # Keeps the full-width space, which JMA's text for Level 5 contains.
    return re.sub(r"[ \n]+", " ", "".join(checker.text))


def app_at(
    now: datetime, at: datetime = AT, change: Callable[[State], None] | None = None
) -> Starlette:
    store, _, _ = replay.load(FIXTURES / "yokohama", at)
    assert store.state is not None
    if change:
        change(store.state)
    return create_app(Config(), store, clock=lambda: now)


def get(app: Starlette, path: str) -> str:
    response = TestClient(app).get(path)
    assert response.status_code == 200, path
    return text_of(response.text)


@pytest.mark.parametrize("language", texts.LANGUAGES)
def test_every_page_in_every_language(language: str) -> None:
    t = texts.load(language)
    client = TestClient(app_at(AT))
    for page in ("", "levels", "status", *municipalities.load()):
        response = client.get(f"/{language}/{page}")
        assert response.status_code == 200
        assert f'<html lang="{t.html_lang}">' in response.text
        text = text_of(response.text)
        assert t.strip(t.raw("ui/footer_source")) in text
        assert t.plain("ui/stale_heading") not in text
        # A phone with bad reception: no second request, and little to load.
        assert not re.search(
            r'<(img|iframe)|<script src|rel="stylesheet"|@import|url\(', response.text
        )
        assert len(gzip.compress(response.content)) < 10_000


@pytest.mark.parametrize("language", texts.LANGUAGES)
@pytest.mark.parametrize("minute", [23, 26, 29, 31, 33, 35, 37, 39])
def test_page_of_a_city_says_it_is_no_evacuation_order(language: str, minute: int) -> None:
    t = texts.load(language)
    at = AT.replace(minute=minute)
    text = get(app_at(at, at), f"/{language}/{FUKUOKA_CITY}")
    city = t.city(municipalities.load()[FUKUOKA_CITY])
    for key in ("order_heading", "order_no", "order_why", "order_unknown"):
        assert t.plain(f"ui/{key}", city=city) in text


@pytest.mark.parametrize("language", texts.LANGUAGES)
@pytest.mark.parametrize(("minute", "level"), [(23, 2), (26, 3), (29, 4), (31, 5)])
def test_levels_are_shown_with_their_action(language: str, minute: int, level: int) -> None:
    t = texts.load(language)
    at = AT.replace(minute=minute)
    text = get(app_at(at, at), f"/{language}/{FUKUOKA_CITY}")
    assert t.plain("ui/level_label", level=t.digit(level)) in text
    assert t.strip(t.raw(f"levels/{level}/official")) in text
    assert t.plain("ui/level_strip_note") in text
    for action in t.data["levels"][str(level)]["action"]:
        assert t.strip(action) in text
    for other in {2, 3, 4, 5} - {level}:
        assert t.strip(t.raw(f"levels/{other}/official")) not in text


@pytest.mark.parametrize("language", texts.LANGUAGES)
def test_quiet_city(language: str) -> None:
    t = texts.load(language)
    city = t.city(municipalities.load()[QUIET])
    assert t.plain("ui/none_in_force", city=city) in get(app_at(AT), f"/{language}/{QUIET}")


@pytest.mark.parametrize("language", texts.LANGUAGES)
@pytest.mark.parametrize("code", [FUKUOKA_CITY, QUIET])
@pytest.mark.parametrize("age", [timedelta(minutes=5, seconds=1), timedelta(days=200)])
def test_old_data_is_never_called_current(language: str, code: str, age: timedelta) -> None:
    t = texts.load(language)
    city = t.city(municipalities.load()[code])
    html = TestClient(app_at(AT + age)).get(f"/{language}/{code}").text
    text = text_of(html)
    assert t.plain("ui/stale_heading") in text
    assert t.plain("ui/stale_poll_old", time=t.time(AT, AT + age)) in text
    assert t.plain("ui/stale_link") in text
    for key in ("none_in_force", "none_in_force_known", "no_level_in_force"):
        assert t.plain(f"ui/{key}", city=city) not in text
    assert t.plain("ui/rivers_none", city=city, since="").split("（")[0].split("(")[0] not in text
    # The banner comes before everything else in the page.
    assert html.index('class="stale" role="alert"') < html.index("<h1>")
    listed = t.plain("ui/stale_list_heading", time=t.time(AT, AT + age)) in text
    assert listed == (code == FUKUOKA_CITY)


@pytest.mark.parametrize("language", texts.LANGUAGES)
def test_list_of_municipalities_has_no_marks_when_old(language: str) -> None:
    fresh = TestClient(app_at(AT)).get(f"/{language}/").text
    old = TestClient(app_at(AT + timedelta(minutes=6))).get(f"/{language}/").text
    assert '<span class="mark' in fresh
    assert '<span class="mark' not in old
    legend = str(texts.load(language)("ui/index_marks"))
    assert legend in fresh
    assert legend not in old


@pytest.mark.parametrize("language", texts.LANGUAGES)
def test_before_the_first_poll(language: str) -> None:
    t = texts.load(language)
    app = create_app(Config(), replay.MemoryStore(), clock=lambda: AT)
    text = get(app, f"/{language}/{QUIET}")
    assert t.plain("ui/stale_no_data") in text
    assert t.plain("ui/none_in_force", city=t.city(municipalities.load()[QUIET])) not in text


@pytest.mark.parametrize("language", texts.LANGUAGES)
@pytest.mark.parametrize("reason", list(Reason))
def test_unknown_is_not_the_same_as_nothing(language: str, reason: Reason) -> None:
    def forget_rain(state: State) -> None:
        state.areas[QUIET]["rain"] = Entry(reason=reason)

    t = texts.load(language)
    city = t.city(municipalities.load()[QUIET])
    app = app_at(AT, change=forget_rain)
    text = get(app, f"/{language}/{QUIET}")
    assert t.plain("ui/none_in_force", city=city) not in text
    assert t.plain("ui/none_in_force_known", city=city) in text
    assert t.plain(f"ui/unknown_{reason}", families=t.raw("families/rain")) in text
    index = TestClient(app).get(f"/{language}/").text
    assert index.count('class="mark unknown"') == 1


def test_floods_are_unknown_until_they_have_been_watched() -> None:
    def just_started(state: State) -> None:
        state.floods_known_since = AT - timedelta(hours=2)

    t = texts.load("en")
    app = app_at(AT, change=just_started)
    text = get(app, f"/en/{QUIET}")
    assert t.plain("ui/rivers_unknown", city="Kurume City") in text
    assert t.plain("ui/none_in_force", city="Kurume City") not in text
    client = TestClient(app)
    assert client.get("/en/").text.count('class="mark unknown"') == 58  # of 60, two have warnings
    assert (
        t.plain("ui/feed_unknown", city="Kurume City") in client.get(f"/en/{QUIET}/feed.xml").text
    )


def test_flood_warning_names_the_river() -> None:
    def onga(state: State) -> None:
        Engine(municipalities.offices()).apply(state, load("flood/20250514004000_0_VXKO50_400000"))

    app = app_at(AT, change=onga)
    assert "River: Onga River, upper reaches 遠賀川上流部" in get(app, "/en/4020500")
    assert "Onga" not in get(app, f"/en/{QUIET}")


def test_code_without_an_explanation_is_shown_by_its_name() -> None:
    def sand(state: State) -> None:
        kinds = (ActiveKind("98", "砂じん警報", "発表"),)
        state.areas[QUIET]["other"].kinds = kinds

    text = get(app_at(AT, change=sand), f"/en/{QUIET}")
    assert "砂じん警報" in text
    assert texts.load("en").plain("ui/unknown_kind") in text


def test_start_page_follows_the_browser() -> None:
    client = TestClient(app_at(AT), follow_redirects=False)
    response = client.get("/", headers={"Accept-Language": "zh-CN,zh;q=0.9"})
    assert (response.status_code, response.headers["location"]) == (302, "/zh/")
    assert response.headers["vary"] == "Accept-Language"


def test_replay_is_marked_on_every_page() -> None:
    store, at, source = replay.load(FIXTURES / "yokohama")
    client = TestClient(create_app(Config(), store, clock=lambda: at, replay=source))
    for path in ("ja/", "en/levels", "zh/status", f"easy/{FUKUOKA_CITY}"):
        html = client.get(f"/{path}").text
        language = path.partition("/")[0]
        assert texts.load(language).html(source[language]) in html
        assert "noindex" in html
    assert client.get(f"/api/v1/municipalities/{FUKUOKA_CITY}").json()["replay"] == source["en"]
    assert "[REPLAY]" in client.get(f"/en/{FUKUOKA_CITY}/feed.xml").text


def test_style_and_script_match_the_security_policy() -> None:
    response = TestClient(app_at(AT)).get("/ja/")
    policy = response.headers["content-security-policy"]
    for tag in ("style", "script"):
        content = re.search(rf"<{tag}>(.*?)</{tag}>", response.text, re.S)
        assert content
        digest = base64.b64encode(hashlib.sha256(content[1].encode()).digest()).decode()
        assert f"{tag}-src 'sha256-{digest}'" in policy
    assert " style=" not in response.text


def test_api() -> None:
    body = TestClient(app_at(AT)).get(f"/api/v1/municipalities/{FUKUOKA_CITY}").json()
    assert body["current"] is True
    assert [w["level"] for w in body["warnings"]] == [4, 4]
    assert not any(w["is_evacuation_order"] for w in body["warnings"])
    assert body["unknown"] == []
    places = TestClient(app_at(AT)).get("/api/v1/municipalities").json()["municipalities"]
    assert len(places) == 60


def test_old_data_has_an_error_status_for_programs() -> None:
    client = TestClient(app_at(AT + timedelta(minutes=6)))
    response = client.get(f"/api/v1/municipalities/{FUKUOKA_CITY}")
    assert response.status_code == 503
    assert response.json()["current"] is False
    for path in ("/health", "/healthz"):
        assert client.get(path).status_code == 503
        assert TestClient(app_at(AT)).get(path).status_code == 200


ATOM = "{http://www.w3.org/2005/Atom}"


def entry_of(app: Starlette, path: str) -> tuple[str, str]:
    root = ET.fromstring(TestClient(app).get(path).content)  # noqa: S314 - our own feed
    (entry,) = root.findall(f"{ATOM}entry")
    return entry.findtext(f"{ATOM}id") or "", entry.findtext(f"{ATOM}title") or ""


@pytest.mark.parametrize("language", texts.LANGUAGES)
def test_feed_entry_changes_with_the_situation(language: str) -> None:
    path = f"/{language}/{FUKUOKA_CITY}/feed.xml"
    t = texts.load(language)
    four = entry_of(app_at(AT), path)
    assert four == entry_of(app_at(AT + timedelta(minutes=3)), path)
    five = entry_of(app_at(AT.replace(minute=31), AT.replace(minute=31)), path)
    old = entry_of(app_at(AT + timedelta(minutes=6)), path)
    assert len({four[0], five[0], old[0]}) == 3
    assert old[1] == t.plain("ui/feed_stale", city=t.city(municipalities.load()[FUKUOKA_CITY]))


class Door:
    def check(self, authorization: str) -> None:
        if authorization != "Bearer good":
            raise NotAllowed("no")


class FakePoller:
    def __init__(self, ok: bool) -> None:
        self.ok, self.polls = ok, 0

    def poll(self) -> PollResult:
        self.polls += 1
        return PollResult(self.ok, 1, ())


@pytest.mark.parametrize(
    ("header", "works", "status"),
    [
        ("Bearer good", True, 200),
        ("Bearer good", False, 502),
        ("Bearer bad", True, 403),
        ("", True, 403),
    ],
)
def test_poll_endpoint(header: str, works: bool, status: int) -> None:
    poller = FakePoller(works)
    app = create_app(Config(), replay.MemoryStore(), poller, Door())  # type: ignore[arg-type]
    client = TestClient(app)
    assert client.get("/internal/poll").status_code == 404
    response = client.post("/internal/poll", headers={"Authorization": header})
    assert response.status_code == status
    assert poller.polls == (status != 403)


def test_poll_endpoint_does_not_exist_locally() -> None:
    assert TestClient(app_at(AT)).post("/internal/poll").status_code == 404


@pytest.mark.parametrize(
    "path",
    ["/xx/", "/ja/1410011", "/ja/nothing", "/xx/4013000/feed.xml", "/api/v1/municipalities/1"],
)
def test_unknown_addresses(path: str) -> None:
    response = TestClient(app_at(AT)).get(path)
    assert response.status_code == 404
    assert "www.jma.go.jp" in response.text


def test_page_survives_a_broken_database() -> None:
    store, _, _ = replay.load(FIXTURES / "yokohama")
    now = [0.0]
    reader = Reader(store, municipalities.offices(), timer=lambda: now[0])
    good = reader.read()

    def broken() -> tuple[State | None, Journal]:
        raise RuntimeError("database gone")

    store.read = broken  # type: ignore[method-assign]
    now[0] = 60
    assert reader.read() is good
    empty = Reader(store, municipalities.offices())
    assert empty.read().journal.last_ok_at is None


def test_status_page_shows_the_measured_delay() -> None:
    store, at, _ = replay.load(FIXTURES / "yokohama")
    for seconds in (40, 50, 130):
        store.journal.add_delay(
            Delay("x", at, at + timedelta(seconds=10), None, at + timedelta(seconds=seconds))
        )
    app = create_app(Config(), store, clock=lambda: at)
    text = get(app, "/en/status")
    assert "From the issue time in the telegram 50 s130 s130 s" in text.replace("\n", "")
    assert (
        json.loads(TestClient(app).get("/api/v1/status").text)["delay_seconds"]["sent"]["median"]
        == 40
    )


def test_a_local_run_needs_no_google_library() -> None:
    script = "import sys; sys.modules['google'] = None; import warning_guide.__main__"
    subprocess.run([sys.executable, "-c", script], check=True)  # noqa: S603 - our own script
