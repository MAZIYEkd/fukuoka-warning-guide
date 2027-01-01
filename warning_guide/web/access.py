"""What the poll endpoint needs to know about checking its caller, without Google's libraries."""

from __future__ import annotations

from typing import Protocol


class NotAllowed(Exception):
    pass


class Guard(Protocol):
    def check(self, authorization: str) -> None:
        """Raises NotAllowed unless the Authorization header is valid."""
