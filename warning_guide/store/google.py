"""Storage on Google Cloud: Firestore for the two documents, Cloud Storage for the telegrams."""

from __future__ import annotations

import gzip
import logging
from collections.abc import Mapping
from typing import Any

import google.cloud.storage as storage
from google.api_core.exceptions import GoogleAPIError, PreconditionFailed
from google.auth.exceptions import GoogleAuthError
from google.cloud import firestore

from .. import journal as journals
from .. import state as states
from ..codes import AGGREGATE_TYPE
from ..journal import Journal
from ..state import State
from . import Change

log = logging.getLogger(__name__)

TIMEOUT = 10

Snapshot = firestore.DocumentSnapshot[Any]


class FirestoreStore:
    def __init__(
        self,
        municipalities: Mapping[str, str],
        client: firestore.Client,
        collection: str = "service",
    ) -> None:
        self._municipalities = municipalities
        self._client = client
        self._state = client.collection(collection).document("state")
        self._journal = client.collection(collection).document("journal")

    def read(self) -> tuple[State | None, Journal]:
        found = {d.id: d for d in self._client.get_all([self._state, self._journal])}
        return self._decode(found["state"], found["journal"])

    def update(self, change: Change) -> None:
        @firestore.transactional
        def run(transaction: firestore.Transaction) -> None:
            before = self._state.get(transaction=transaction, timeout=TIMEOUT)
            state, journal = self._decode(
                before, self._journal.get(transaction=transaction, timeout=TIMEOUT)
            )
            text = states.encode(change(state, journal))
            # Most polls bring nothing new, and a write that changes nothing still costs one.
            if not before.exists or before.get("json") != text:
                transaction.set(self._state, {"json": text})
            transaction.set(self._journal, {"json": journals.encode(journal)})

        run(self._client.transaction())

    def _decode(self, state: Snapshot, journal: Snapshot) -> tuple[State | None, Journal]:
        return (
            states.decode(state.get("json"), self._municipalities) if state.exists else None,
            journals.decode(journal.get("json")) if journal.exists else Journal(),
        )


class BucketArchive:
    def __init__(self, client: storage.Client, bucket: str) -> None:
        self._bucket = client.bucket(bucket)

    def put(self, telegram_id: str, xml: bytes) -> None:
        # The aggregates are larger and less interesting; the bucket deletes them sooner.
        folder = "aggregates" if AGGREGATE_TYPE in telegram_id else "telegrams"
        blob = self._bucket.blob(f"{folder}/{telegram_id[:8]}/{telegram_id}.xml")
        blob.content_encoding = "gzip"
        try:
            blob.upload_from_string(
                gzip.compress(xml, mtime=0),
                content_type="application/xml",
                if_generation_match=0,
                timeout=TIMEOUT,
            )
        except PreconditionFailed:
            pass  # already there
        except (GoogleAPIError, GoogleAuthError, OSError) as error:
            log.error("archive failed", extra={"telegram": telegram_id, "error": str(error)})
