"""Where the state is kept.

Two documents are enough: the state (about 100 kB) and the journal of the poller. Keeping them in
one piece each makes every page view one or two reads and every poll one transaction.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from ..journal import Journal
from ..state import State

Change = Callable[[State | None, Journal], State]


class Store(Protocol):
    def read(self) -> tuple[State | None, Journal]: ...

    def update(self, change: Change) -> None:
        """Runs `change` on the stored state and saves the result, all in one transaction.

        `change` edits the journal in place and may be called more than once.
        """


class Archive(Protocol):
    def put(self, telegram_id: str, xml: bytes) -> None:
        """Keeps the original telegram. Storing the same one again does nothing.

        A failure is logged and not raised: the page must not wait for the archive.
        """
