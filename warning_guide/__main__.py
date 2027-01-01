"""Starts the service.

    python -m warning_guide                     one process, data in ./data, polls by itself
    python -m warning_guide --replay FOLDER     shows recorded telegrams, clearly marked

On Google Cloud the same command runs with STORAGE=google and is polled by Cloud Scheduler.
"""

from __future__ import annotations

import argparse
import logging
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path

import uvicorn
from starlette.applications import Starlette

from . import logs, municipalities, replay
from .config import Config
from .jma import JmaClient
from .journal import POLL_INTERVAL
from .poller import Poller
from .store import Archive, Store
from .store.local import FolderArchive, SqliteStore
from .web import create_app

log = logging.getLogger(__name__)
PREFECTURE = "福岡県"


def build(config: Config) -> tuple[Starlette, Poller]:
    offices = municipalities.offices()
    store: Store
    archive: Archive
    guard = None
    if config.storage == "google":
        # Imported here so that a local run does not need the Google libraries.
        import google.cloud.storage as storage
        from google.cloud import firestore

        from .store.google import BucketArchive, FirestoreStore
        from .web.auth import SchedulerGuard

        store = FirestoreStore(offices, firestore.Client())
        archive = BucketArchive(storage.Client(), config.raw_bucket)
        guard = SchedulerGuard(config.poll_audience, config.poll_caller)
    else:
        folder = Path(config.data_folder)
        store = SqliteStore(folder / "state.sqlite", offices)
        archive = FolderArchive(folder / "raw")
    poller = Poller(store, JmaClient(), archive, offices, PREFECTURE)
    return create_app(config, store, poller, guard), poller


def poll_forever(poller: Poller, every: timedelta, stop: threading.Event) -> None:
    while True:
        try:
            poller.poll()
        except Exception:  # the next round may work again, and the page shows that data is old
            log.exception("poll failed")
        if stop.wait(every.total_seconds()):
            return


def main() -> None:
    parser = argparse.ArgumentParser(prog="warning_guide", description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--replay", type=Path, metavar="FOLDER")
    parser.add_argument(
        "--at", type=datetime.fromisoformat, help="replay up to this time, with its zone"
    )
    parser.add_argument(
        "--now",
        type=datetime.fromisoformat,
        help="what the clock says in a replay; later than --at shows how old data looks",
    )
    arguments = parser.parse_args()
    config = Config.from_environment()
    logs.configure(as_json=config.storage == "google")

    stop = threading.Event()
    if arguments.replay:
        store, at, source = replay.load(arguments.replay, arguments.at)
        now = arguments.now or at
        app = create_app(config, store, clock=lambda: now, replay=source)
    else:
        app, poller = build(config)
        if config.storage == "local":
            threading.Thread(
                target=poll_forever, args=(poller, POLL_INTERVAL, stop), daemon=True
            ).start()
    try:
        uvicorn.run(
            app,
            host=arguments.host,
            port=arguments.port,
            log_config=None,
            access_log=False,
            # Behind Google's front end the original scheme comes in a header, and nothing else can
            # reach the container. Without it, redirects would point to http.
            forwarded_allow_ips="*" if config.storage == "google" else None,
        )
    finally:
        stop.set()


if __name__ == "__main__":
    main()
