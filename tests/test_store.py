"""The same tests for both stores. The Firestore half needs the emulator:

tools/firestore-emulator.sh uv run pytest
"""

from __future__ import annotations

import gzip
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from warning_guide import municipalities
from warning_guide.journal import Journal
from warning_guide.state import Engine, State
from warning_guide.store import Store
from warning_guide.store.local import FolderArchive, SqliteStore

from .conftest import FUKUOKA_CITY, codes, load

OFFICES = municipalities.offices()
STORM = "fukuoka/20270101024947_0_VPWW58_400000"


@pytest.fixture(params=["sqlite", "firestore"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Store:
    if request.param == "sqlite":
        return SqliteStore(tmp_path / "state.sqlite", OFFICES)
    if "FIRESTORE_EMULATOR_HOST" not in os.environ:
        pytest.skip("the Firestore emulator is not running")
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore

    from warning_guide.store.google import FirestoreStore

    client = firestore.Client(project="demo-test", credentials=AnonymousCredentials())
    return FirestoreStore(OFFICES, client, collection=f"test-{uuid.uuid4()}")


def apply_storm(state: State | None, journal: Journal) -> State:
    state = state or State.empty(OFFICES)
    Engine(OFFICES).apply(state, load(STORM))
    journal.count_attempt(datetime.now(UTC), ok=True)
    return state


def test_empty_store(store: Store) -> None:
    assert store.read() == (None, Journal())


def test_what_is_written_can_be_read(store: Store) -> None:
    store.update(apply_storm)
    state, journal = store.read()
    assert state is not None
    assert codes(state, FUKUOKA_CITY, "wind") == {"13"}
    assert sum(day.polls for day in journal.days.values()) == 1


def test_failed_change_leaves_everything_as_it_was(store: Store) -> None:
    store.update(apply_storm)
    before = store.read()

    def fail(state: State | None, journal: Journal) -> State:
        journal.seen.append("x")
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError, match="bug"):
        store.update(fail)
    assert store.read() == before


def test_changes_at_the_same_time_are_not_lost(store: Store) -> None:
    store.update(apply_storm)
    start = threading.Barrier(4)
    errors: list[Exception] = []

    def add(name: str) -> None:
        def change(state: State | None, journal: Journal) -> State:
            assert state is not None
            journal.seen.append(name)
            return state

        start.wait()
        try:
            store.update(change)
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=add, args=(str(n),)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert sorted(store.read()[1].seen) == ["0", "1", "2", "3"]


def test_local_archive_keeps_the_first_copy(tmp_path: Path) -> None:
    archive = FolderArchive(tmp_path)
    archive.put("20270101024947_0_VPWW58_400000", b"<a/>")
    archive.put("20270101024947_0_VPWW58_400000", b"<b/>")
    (path,) = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert gzip.decompress(path.read_bytes()) == b"<a/>"


class FakeBlob:
    def __init__(self, name: str, uploads: list[Any], error: Exception | None) -> None:
        self.name, self.uploads, self.error = name, uploads, error
        self.content_encoding = ""

    def upload_from_string(self, data: bytes, **options: Any) -> None:
        if self.error:
            raise self.error
        self.uploads.append((self.name, self.content_encoding, gzip.decompress(data), options))


class FakeBucket:
    """Cloud Storage has no official emulator, so this only checks what would be sent."""

    def __init__(self, error: Exception | None = None) -> None:
        self.uploads: list[Any] = []
        self.error = error

    def bucket(self, name: str) -> FakeBucket:
        return self

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(name, self.uploads, self.error)


def test_bucket_archive() -> None:
    from google.api_core.exceptions import PreconditionFailed, ServiceUnavailable

    from warning_guide.store.google import BucketArchive

    bucket = FakeBucket()
    archive = BucketArchive(bucket, "raw")  # type: ignore[arg-type]
    archive.put("20270101024947_0_VPWW58_400000", b"<a/>")
    archive.put("20270101044104_0_VPWS50_010000", b"<b/>")
    assert [(name, coding, xml) for name, coding, xml, _ in bucket.uploads] == [
        ("telegrams/20270101/20270101024947_0_VPWW58_400000.xml", "gzip", b"<a/>"),
        ("aggregates/20270101/20270101044104_0_VPWS50_010000.xml", "gzip", b"<b/>"),
    ]
    assert bucket.uploads[0][3]["if_generation_match"] == 0
    # A second copy or a broken archive must not stop the poll.
    for error in (PreconditionFailed("exists"), ServiceUnavailable("down")):
        BucketArchive(FakeBucket(error), "raw").put("20270101024947_0_VPWW58_400000", b"<a/>")  # type: ignore[arg-type]
