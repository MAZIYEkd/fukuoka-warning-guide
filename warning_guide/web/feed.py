"""An Atom feed with the present situation of one municipality.

The feed always has exactly one entry. Its id changes when the set of warnings changes, so a feed
reader announces every change, and it changes once more when the service loses contact with JMA.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from datetime import datetime
from typing import Final

from markupsafe import Markup

from ..freshness import Freshness, Problem
from ..journal import Journal
from ..municipalities import Municipality
from ..state import State
from ..texts import Texts
from ..view import situation

ATOM: Final = "http://www.w3.org/2005/Atom"
STALE_KEY: Final = {
    Problem.NO_DATA: "ui/stale_no_data",
    Problem.POLL_OLD: "ui/stale_poll_old",
    Problem.SOURCE_OLD: "ui/stale_source_old",
}


def build(
    t: Texts,
    place: Municipality,
    state: State,
    journal: Journal,
    freshness: Freshness,
    base: str,
    now: datetime,
    replay: Mapping[str, str] | None,
) -> bytes:
    page = f"{base}/{t.language}/{place.code}"
    city = t.city(place)
    body: list[Markup] = []
    if freshness.problem:
        changed = freshness.checked_at or journal.last_attempt_at or now
        when = t.time(changed, now)
        title = t.plain("ui/feed_stale", city=city)
        key = [freshness.problem.value]
        body.append(t(STALE_KEY[freshness.problem], time=when))
    else:
        found = situation(state, freshness, place.code)
        entries = [*state.areas[place.code].values()]
        entries += [river.entry for river in state.rivers_of(place.code)]
        changed = max((entry.since for entry in entries if entry.since), default=now)
        names = [t.kind_name(item.kind) for item in found.items]
        unknown = [name for families in found.unknown.values() for name in families]
        if not found.floods_known:
            unknown.append("flood")
        if names:
            listed = t.raw("ui/separator").join(names)
            title = t.strip(f"{city}{': ' if t.language == 'en' else '：'}{listed}")
        else:
            title = t.plain("ui/feed_unknown" if unknown else "ui/feed_none", city=city)
        key = [f"{item.family}{item.kind.code}{item.river}" for item in found.items] + unknown
        for item in found.items:
            body.append(t.html("{name}", name=t.kind_name(item.kind)))
        if not found.items and not unknown:
            body.append(t("ui/none_in_force", city=city))
        body.append(t("ui/order_why", city=city))
    if replay:
        title = f"[REPLAY] {title}"
        body.insert(0, t("ui/replay", source=replay[t.language]))

    digest = hashlib.sha256("|".join([changed.isoformat(), *key]).encode()).hexdigest()[:16]
    html = Markup("").join(Markup("<p>{}</p>").format(text) for text in body)
    html += Markup('<p><a href="{}">{}</a></p>').format(page, page)

    ET.register_namespace("", ATOM)
    root = ET.Element(
        f"{{{ATOM}}}feed", {"{http://www.w3.org/XML/1998/namespace}lang": t.html_lang}
    )
    _add(root, "id", f"{page}/feed.xml")
    _add(root, "title", t.plain("ui/feed_title", city=city))
    _add(root, "updated", changed.isoformat())
    ET.SubElement(root, f"{{{ATOM}}}link", rel="self", href=f"{page}/feed.xml")
    ET.SubElement(root, f"{{{ATOM}}}link", rel="alternate", href=page)
    _add(ET.SubElement(root, f"{{{ATOM}}}author"), "name", t.plain("ui/site"))
    _add(root, "rights", t.strip(t.raw("ui/footer_source")))
    entry = ET.SubElement(root, f"{{{ATOM}}}entry")
    _add(entry, "id", f"{page}#{digest}")
    _add(entry, "title", title)
    _add(entry, "updated", changed.isoformat())
    ET.SubElement(entry, f"{{{ATOM}}}link", rel="alternate", href=page)
    _add(entry, "content", str(html), type="html")
    document: bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return document


def _add(parent: ET.Element, name: str, text: str, **attributes: str) -> None:
    element = ET.SubElement(parent, f"{{{ATOM}}}{name}", attributes)
    element.text = text
