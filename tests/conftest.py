from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from warning_guide import jma, municipalities
from warning_guide.poller import Poller
from warning_guide.replay import MemoryStore
from warning_guide.state import Engine, State
from warning_guide.telegram import Telegram, parse

FIXTURES = Path(__file__).parent / "fixtures"
FUKUOKA_CITY = "4013000"
YOKOHAMA = "1410011"


def read(path: str) -> bytes:
    return (FIXTURES / f"{path}.xml").read_bytes()


def load(path: str, **replacements: str) -> Telegram:
    """Parses a fixture, after changing the text of elements: load(path, InfoType="取消")."""
    return parse(path.split("/")[-1], edit(read(path), **replacements))


def edit(xml: bytes, **replacements: str) -> bytes:
    """Replaces the text of the first element with each of the given names."""
    text = xml.decode()
    for name, value in replacements.items():
        start = text.index(f"<{name}>") + len(name) + 2
        text = text[:start] + value + text[text.index(f"</{name}>", start) :]
    return text.encode()


def codes(state: State, municipality: str, family: str) -> set[str]:
    return {kind.code for kind in state.areas[municipality][family].kinds}


@pytest.fixture
def engine() -> Engine:
    """Follows a few municipalities of Kanagawa, which JMA's sample timelines are about."""
    return Engine({YOKOHAMA: "140000", "1410012": "140000", "1413000": "140000"})


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def forward(self, **amount: float) -> None:
        self.now += timedelta(**amount)


class FakeJma:
    """JMA's servers, as far as the poller uses them."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.feeds: dict[str, list[jma.FeedEntry]] = {
            jma.EXTRA: [],
            jma.EXTRA_LONG: [],
            jma.REGULAR: [],
        }
        self.telegrams: dict[str, bytes] = {}
        self.page: Any = None
        self.broken: set[str] = set()
        self.fetched: list[str] = []
        self.version = 0

    def publish(
        self, path: str, xml: bytes | None = None, feed: str = jma.EXTRA, at: datetime | None = None
    ) -> str:
        name = path.split("/")[-1]
        url = f"{jma.TELEGRAMS}{name}.xml"
        self.telegrams[url] = xml if xml is not None else read(path)
        self.feeds[feed].append(jma.FeedEntry(name, url, at or self.clock.now))
        if feed == jma.EXTRA:
            self.feeds[jma.EXTRA_LONG].append(self.feeds[feed][-1])
        self.version += 1
        return name

    def feed(self, url: str, etag: str = "") -> jma.Feed | None:
        self._request(url)
        if etag and etag == str(self.version):
            return None
        return jma.Feed(
            self.clock.now, self.clock.now, str(self.version), tuple(self.feeds.get(url, ()))
        )

    def telegram(self, url: str) -> bytes:
        self._request(url)
        return self.telegrams[url]

    def page_data(self, office: str) -> Any:
        self._request("page")
        if self.page is None:
            raise httpx.ConnectError("no page")
        return self.page

    def _request(self, url: str) -> None:
        self.fetched.append(url)
        if any(part in url for part in self.broken):
            raise httpx.ConnectError("connection refused")


class Shelf:
    def __init__(self) -> None:
        self.kept: dict[str, bytes] = {}

    def put(self, telegram_id: str, xml: bytes) -> None:
        self.kept[telegram_id] = xml


class World:
    """A poller with everything around it."""

    def __init__(self) -> None:
        self.clock = Clock(datetime(2027, 1, 1, 4, 41, 30, tzinfo=UTC))
        self.jma = FakeJma(self.clock)
        self.store = MemoryStore()
        self.archive = Shelf()

    def poller(self) -> Poller:
        return Poller(
            self.store, self.jma, self.archive, municipalities.offices(), "福岡県", self.clock
        )

    def poll(self, minutes: float = 0) -> Any:
        self.clock.forward(minutes=minutes)
        return self.poller().poll()

    @property
    def state(self) -> State:
        assert self.store.state is not None
        return self.store.state


@pytest.fixture
def world() -> World:
    return World()
