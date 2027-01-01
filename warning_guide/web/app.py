"""Routes and handlers."""

from __future__ import annotations

import base64
import hashlib
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from importlib.resources import files
from typing import Any, Final

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from .. import municipalities, texts
from ..config import Config
from ..freshness import Freshness, judge
from ..journal import Journal
from ..municipalities import Municipality
from ..poller import Poller
from ..state import State
from ..store import Store
from ..view import Situation, situation
from . import api, feed, guide, statistics
from .access import Guard, NotAllowed

log = logging.getLogger(__name__)

# The state changes at most once a minute, and a busy page should not read the database for every
# visitor.
CACHE_SECONDS: Final = 10
# Shown by the script of an open page when it has not been reloaded for this long.
PAGE_OLD_SECONDS: Final = 300


@dataclass(frozen=True, slots=True)
class Snapshot:
    state: State
    journal: Journal


class Reader:
    """Reads the store, keeps the result for a few seconds, and survives a failing database.

    If the database cannot be read, the last copy is used. It carries the time of the last good
    poll, so it turns into "out of date" by itself after a few minutes.
    """

    def __init__(
        self,
        store: Store,
        offices: Mapping[str, str],
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._offices = offices
        self._timer = timer
        self._lock = threading.Lock()
        self._copy: Snapshot | None = None
        self._read_at = float("-inf")

    def read(self) -> Snapshot:
        with self._lock:
            if self._copy and self._timer() - self._read_at < CACHE_SECONDS:
                return self._copy
            try:
                state, journal = self._store.read()
                self._copy = Snapshot(state or State.empty(self._offices), journal)
            except Exception:  # whatever the database client raises, the page has to answer
                log.exception("the store cannot be read")
                self._copy = self._copy or Snapshot(State.empty(self._offices), Journal())
            self._read_at = self._timer()
            return self._copy

    def forget(self) -> None:
        with self._lock:
            self._read_at = float("-inf")


class Site:
    def __init__(
        self,
        config: Config,
        store: Store,
        poller: Poller | None,
        guard: Guard | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        replay: Mapping[str, str] | None = None,
    ) -> None:
        self.config = config
        self.poller = poller
        self.guard = guard
        self.clock = clock
        self.replay = replay
        self.places = municipalities.load()
        self.reader = Reader(store, municipalities.offices())

        static = files("warning_guide.web") / "static"
        self.style = (static / "style.css").read_text("utf-8")
        self.script = (static / "page.js").read_text("utf-8")
        self.icon = (static / "icon.svg").read_bytes()
        self.policy = "; ".join(
            (
                "default-src 'none'",
                f"style-src '{_hash(self.style)}'",
                f"script-src '{_hash(self.script)}'",
                "img-src 'self'",
                "base-uri 'none'",
                "form-action 'none'",
                "frame-ancestors 'none'",
            )
        )
        self.templates = Environment(
            loader=PackageLoader("warning_guide.web"),
            autoescape=True,
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )

    # Pages

    def start(self, request: Request) -> Response:
        language = texts.preferred(request.headers.get("accept-language", ""))
        return RedirectResponse(
            f"/{language}/", HTTPStatus.FOUND, headers={"Vary": "Accept-Language"}
        )

    def index(self, request: Request) -> Response:
        snapshot, freshness = self._look()
        regions: dict[str, list[tuple[Municipality, Situation]]] = {}
        for code, place in self.places.items():
            found = situation(snapshot.state, freshness, code)
            regions.setdefault(place.region, []).append((place, found))
        return self._page(request, "index.html", freshness, regions=regions)

    def municipality(self, request: Request) -> Response:
        place = self._place(request)
        snapshot, freshness = self._look()
        return self._page(
            request,
            "municipality.html",
            freshness,
            place=place,
            now_in_force=situation(snapshot.state, freshness, place.code),
        )

    def guide(self, request: Request) -> Response:
        _, freshness = self._look()
        return self._page(request, "guide.html", freshness, guide=guide)

    def status(self, request: Request) -> Response:
        snapshot, freshness = self._look()
        return self._page(
            request,
            "status.html",
            freshness,
            journal=snapshot.journal,
            state=snapshot.state,
            delays=statistics.delays(snapshot.journal),
        )

    def feed(self, request: Request) -> Response:
        place = self._place(request)
        snapshot, freshness = self._look()
        body = feed.build(
            self._texts(request),
            place,
            snapshot.state,
            snapshot.journal,
            freshness,
            self._base(request),
            self.clock(),
            self.replay,
        )
        return Response(
            body, media_type="application/atom+xml", headers={"Cache-Control": "max-age=60"}
        )

    # For programs

    def api_municipalities(self, request: Request) -> Response:
        return api.answer(api.municipality_list(self.places, self._base(request)), cache=3600)

    def api_municipality(self, request: Request) -> Response:
        snapshot, freshness = self._look()
        place = self._place(request)
        body = api.municipality(place, snapshot.state, freshness, self.replay)
        # An old state with status 200 is how software came to show outdated warnings from JMA's
        # frozen file for months, so this one fails visibly.
        status = HTTPStatus.OK if freshness.is_current else HTTPStatus.SERVICE_UNAVAILABLE
        return api.answer(body, status)

    def api_status(self, request: Request) -> Response:
        snapshot, freshness = self._look()
        return api.answer(api.status(snapshot.state, snapshot.journal, freshness))

    def health(self, request: Request) -> Response:
        """503 if the warnings on the pages may be out of date, so that a monitor notices."""
        _, freshness = self._look()
        status = HTTPStatus.OK if freshness.is_current else HTTPStatus.SERVICE_UNAVAILABLE
        return api.answer(api.freshness(freshness), status)

    def poll(self, request: Request) -> Response:
        if self.poller is None or self.guard is None:
            raise HTTPException(HTTPStatus.NOT_FOUND)
        try:
            self.guard.check(request.headers.get("authorization", ""))
        except NotAllowed as error:
            log.warning("poll refused", extra={"reason": str(error)})
            raise HTTPException(HTTPStatus.FORBIDDEN) from error
        result = self.poller.poll()
        self.reader.forget()
        status = HTTPStatus.OK if result.ok else HTTPStatus.BAD_GATEWAY
        return JSONResponse({"ok": result.ok, "applied": result.applied}, status)

    def favicon(self, request: Request) -> Response:
        return Response(
            self.icon, media_type="image/svg+xml", headers={"Cache-Control": "max-age=86400"}
        )

    def failed(self, request: Request, error: Exception) -> Response:
        status = error.status_code if isinstance(error, HTTPException) else 500
        return Response(
            f"{status} {HTTPStatus(status).phrase}\n\n"
            "https://www.jma.go.jp/bosai/warning/ (気象庁 警報・注意報)\n",
            status,
            media_type="text/plain; charset=utf-8",
        )

    # Helpers

    def _look(self) -> tuple[Snapshot, Freshness]:
        snapshot = self.reader.read()
        return snapshot, judge(snapshot.state, snapshot.journal, self.clock())

    def _place(self, request: Request) -> Municipality:
        place = self.places.get(request.path_params["code"])
        if place is None:
            raise HTTPException(HTTPStatus.NOT_FOUND)
        return place

    def _texts(self, request: Request) -> texts.Texts:
        language = request.path_params["language"]
        if language not in texts.LANGUAGES:
            raise HTTPException(HTTPStatus.NOT_FOUND)
        return texts.load(language)

    def _base(self, request: Request) -> str:
        return self.config.base_url or str(request.base_url).rstrip("/")

    def _page(
        self, request: Request, template: str, freshness: Freshness, **values: Any
    ) -> Response:
        t = self._texts(request)
        html = self.templates.get_template(template).render(
            t=t,
            freshness=freshness,
            now=self.clock(),
            replay=self.replay,
            base=self._base(request),
            rest=request.url.path.removeprefix(f"/{t.language}/"),
            languages={code: texts.load(code) for code in texts.LANGUAGES},
            source_url=self.config.source_url,
            style=Markup(self.style),  # noqa: S704 - our own file
            script=Markup(self.script),  # noqa: S704 - our own file
            page_old_seconds=PAGE_OLD_SECONDS,
            **values,
        )
        return HTMLResponse(
            html,
            headers={
                "Content-Security-Policy": self.policy,
                "Content-Language": t.html_lang,
                "Cache-Control": "no-cache",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )


def _hash(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


def create_app(
    config: Config,
    store: Store,
    poller: Poller | None = None,
    guard: Guard | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    replay: Mapping[str, str] | None = None,
) -> Starlette:
    site = Site(config, store, poller, guard, clock, replay)
    return Starlette(
        routes=[
            Route("/", site.start),
            Route("/health", site.health),
            # Asked for under this name, but Google's front end keeps some paths ending in "z" to
            # itself (https://cloud.google.com/run/docs/known-issues), so monitors use /health.
            Route("/healthz", site.health),
            Route("/icon.svg", site.favicon),
            Route("/internal/poll", site.poll, methods=["POST"]),
            Route("/api/v1/municipalities", site.api_municipalities),
            Route("/api/v1/municipalities/{code}", site.api_municipality),
            Route("/api/v1/status", site.api_status),
            Route("/{language}/", site.index),
            Route("/{language}/levels", site.guide),
            Route("/{language}/status", site.status),
            Route("/{language}/{code}", site.municipality),
            Route("/{language}/{code}/feed.xml", site.feed),
        ],
        middleware=[Middleware(GZipMiddleware, minimum_size=500)],
        exception_handlers={HTTPException: site.failed, Exception: site.failed},
    )
