"""Reads the public data of the Japan Meteorological Agency.

Terms (https://xml.kishou.go.jp/xmlpull.html): no registration, at most 10 GB a day, and polling
should use conditional requests. A day of this service is less than 0.1 GB, see docs/cost.md.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final, Protocol

import httpx

from .telegram import ID_PATTERN

ATOM: Final = "{http://www.w3.org/2005/Atom}"
FEEDS: Final = "https://www.data.jma.go.jp/developer/xml/feed"
# "extra" has the warnings of the last hours, "extra_l" the same for several days. The aggregate
# telegram is published on a fixed schedule and therefore listed in "regular".
EXTRA: Final = f"{FEEDS}/extra.xml"
EXTRA_LONG: Final = f"{FEEDS}/extra_l.xml"
REGULAR: Final = f"{FEEDS}/regular.xml"
REGULAR_LONG: Final = f"{FEEDS}/regular_l.xml"
TELEGRAMS: Final = "https://www.data.jma.go.jp/developer/xml/data/"
# The address without "r8" still answers with status 200, but its content stopped on 28 May 2026.
PAGE_DATA: Final = "https://www.jma.go.jp/bosai/warning/data/r8/{office}.json"

FILE_NAME = re.compile(r"/([^/]+)\.xml$")


@dataclass(frozen=True, slots=True)
class FeedEntry:
    id: str
    url: str
    updated: datetime


@dataclass(frozen=True, slots=True)
class Feed:
    updated: datetime
    # When the feed file was written, from the HTTP header.
    published: datetime | None
    etag: str
    entries: tuple[FeedEntry, ...]


class Source(Protocol):
    def feed(self, url: str, etag: str = "") -> Feed | None:
        """Returns None if the feed has not changed since `etag`."""

    def telegram(self, url: str) -> bytes: ...

    def page_data(self, office: str) -> Any: ...


class JmaClient:
    def __init__(self, timeout: float = 10.0) -> None:
        self._http = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": "fukuoka-warning-guide/0.1"},
        )

    def _get(self, url: str, headers: dict[str, str] | None = None) -> httpx.Response:
        try:
            return self._http.get(url, headers=headers)
        except httpx.TransportError:
            return self._http.get(url, headers=headers)

    def feed(self, url: str, etag: str = "") -> Feed | None:
        response = self._get(url, {"If-None-Match": etag} if etag else None)
        if response.status_code == httpx.codes.NOT_MODIFIED:
            return None
        response.raise_for_status()
        modified = response.headers.get("last-modified")
        return parse_feed(
            response.content,
            etag=response.headers.get("etag", ""),
            published=parsedate_to_datetime(modified) if modified else None,
        )

    def telegram(self, url: str) -> bytes:
        if not url.startswith(TELEGRAMS):
            raise ValueError(f"not a telegram of JMA: {url}")
        return self._get(url).raise_for_status().content

    def page_data(self, office: str) -> Any:
        return self._get(PAGE_DATA.format(office=office)).raise_for_status().json()

    def close(self) -> None:
        self._http.close()


def parse_feed(xml: bytes, etag: str = "", published: datetime | None = None) -> Feed:
    root = ET.fromstring(xml)  # noqa: S314 - JMA over TLS; expat limits entity expansion
    updated = root.findtext(f"{ATOM}updated")
    if root.tag != f"{ATOM}feed" or not updated:
        raise ValueError("not an Atom feed")
    entries = []
    for element in root.iter(f"{ATOM}entry"):
        link = element.find(f"{ATOM}link")
        url = link.get("href", "") if link is not None else ""
        name = FILE_NAME.search(url)
        if name and ID_PATTERN.match(name[1]):
            entries.append(
                FeedEntry(
                    id=name[1],
                    url=url,
                    updated=datetime.fromisoformat(element.findtext(f"{ATOM}updated") or ""),
                )
            )
    return Feed(
        updated=datetime.fromisoformat(updated),
        published=published,
        etag=etag,
        entries=tuple(entries),
    )
