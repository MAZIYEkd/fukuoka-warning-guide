"""Storage for running on one's own machine: a SQLite file and a folder."""

from __future__ import annotations

import gzip
import logging
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from .. import journal as journals
from .. import state as states
from ..journal import Journal
from ..state import State
from . import Change

log = logging.getLogger(__name__)


class SqliteStore:
    def __init__(self, path: Path, municipalities: Mapping[str, str]) -> None:
        self._path = path
        self._municipalities = municipalities
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("CREATE TABLE IF NOT EXISTS documents (name TEXT PRIMARY KEY, json TEXT)")

    def read(self) -> tuple[State | None, Journal]:
        with self._connect() as db:
            return self._load(db)

    def update(self, change: Change) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            state, journal = self._load(db)
            state = change(state, journal)
            db.executemany(
                "INSERT OR REPLACE INTO documents VALUES (?, ?)",
                [("state", states.encode(state)), ("journal", journals.encode(journal))],
            )
            db.execute("COMMIT")

    def _load(self, db: sqlite3.Connection) -> tuple[State | None, Journal]:
        rows = dict(db.execute("SELECT name, json FROM documents").fetchall())
        state = states.decode(rows["state"], self._municipalities) if "state" in rows else None
        return state, journals.decode(rows["journal"]) if "journal" in rows else Journal()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=30, isolation_level=None)
        try:
            yield db
        finally:
            # Closing without COMMIT rolls back.
            db.close()


class FolderArchive:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def put(self, telegram_id: str, xml: bytes) -> None:
        path = self._folder / f"{telegram_id}.xml.gz"
        if path.exists():
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.compress(xml, mtime=0))
        except OSError as error:
            log.error("archive failed", extra={"telegram": telegram_id, "error": str(error)})
