"""Checks that a call to the poll endpoint comes from Cloud Scheduler.

The pages are public, so Cloud Run lets every request through and this check has to be made here.
Cloud Scheduler signs in with an OIDC token of its service account. The token must be signed by
Google, made for this service, and belong to exactly that account.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from typing import Final

import httpx
from google.auth import jwt
from google.auth.exceptions import GoogleAuthError

from .access import NotAllowed

GOOGLE_CERTIFICATES: Final = "https://www.googleapis.com/oauth2/v1/certs"
ISSUERS: Final = ("https://accounts.google.com", "accounts.google.com")
KEEP_SECONDS: Final = 3600
# A token with an unknown key makes us look for new keys, but not more often than this.
RETRY_SECONDS: Final = 60


def fetch_certificates() -> Mapping[str, str]:
    certificates: Mapping[str, str] = (
        httpx.get(GOOGLE_CERTIFICATES, timeout=5).raise_for_status().json()
    )
    return certificates


class SchedulerGuard:
    def __init__(
        self,
        audience: str,
        caller: str,
        certificates: Callable[[], Mapping[str, str]] = fetch_certificates,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not audience or not caller:
            raise ValueError("the poll endpoint needs an audience and a caller")
        self._audience = audience
        self._caller = caller
        self._fetch = certificates
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: Mapping[str, str] = {}
        self._fetched_at = float("-inf")

    def check(self, authorization: str) -> None:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise NotAllowed("no token")
        try:
            key_id = jwt.decode_header(token).get("kid", "")
            claims = jwt.decode(
                token,
                certs=self._certificates(key_id),
                audience=self._audience,
                clock_skew_in_seconds=10,
            )
        except (ValueError, GoogleAuthError) as error:
            raise NotAllowed(f"invalid token: {error}") from error
        if claims.get("iss") not in ISSUERS:
            raise NotAllowed("wrong issuer")
        if claims.get("email") != self._caller or claims.get("email_verified") is not True:
            raise NotAllowed("wrong caller")

    def _certificates(self, key_id: str) -> Mapping[str, str]:
        with self._lock:
            age = self._clock() - self._fetched_at
            if age > KEEP_SECONDS or (key_id not in self._keys and age > RETRY_SECONDS):
                try:
                    self._keys = self._fetch()
                except (httpx.HTTPError, ValueError) as error:
                    if not self._keys:
                        raise NotAllowed(f"no certificates: {error}") from error
                self._fetched_at = self._clock()
            return self._keys
