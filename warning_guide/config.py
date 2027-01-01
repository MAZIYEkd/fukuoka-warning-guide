"""Settings from the environment."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True, slots=True)
class Config:
    # "local" keeps everything in a SQLite file and polls by itself. "google" uses Firestore and
    # Cloud Storage and waits for Cloud Scheduler to call the poll endpoint.
    storage: str = "local"
    data_folder: str = "data"
    raw_bucket: str = ""
    poll_audience: str = ""
    poll_caller: str = ""
    # Address of the site without a slash at the end, for links in feeds. Empty: taken from the
    # request, which is fine locally.
    base_url: str = ""
    source_url: str = "https://github.com/MAZIYEkd/fukuoka-warning-guide"

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] = os.environ) -> Self:
        config = cls(
            storage=environment.get("STORAGE", "local"),
            data_folder=environment.get("DATA_FOLDER", "data"),
            raw_bucket=environment.get("RAW_BUCKET", ""),
            poll_audience=environment.get("POLL_AUDIENCE", ""),
            poll_caller=environment.get("POLL_CALLER", ""),
            base_url=environment.get("BASE_URL", "").rstrip("/"),
        )
        if config.storage not in ("local", "google"):
            raise ValueError(f"STORAGE must be local or google, not {config.storage!r}")
        if config.storage == "google":
            missing = [
                name.upper()
                for name in ("raw_bucket", "poll_audience", "poll_caller", "base_url")
                if not getattr(config, name)
            ]
            if missing:
                raise ValueError(f"missing settings: {', '.join(missing)}")
        return config
