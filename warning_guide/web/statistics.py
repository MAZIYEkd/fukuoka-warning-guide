"""Figures for the status page, all computed from the journal of the poller."""

from __future__ import annotations

from ..journal import Journal, Spread, spread


def delays(journal: Journal) -> dict[str, Spread]:
    """Seconds from the issue of a telegram to this service, in total and for two of its parts."""
    recorded = journal.delays
    found = {
        "issue": spread([(d.stored_at - d.report_at).total_seconds() for d in recorded]),
        "sent": spread([(d.stored_at - d.sent_at).total_seconds() for d in recorded]),
        "listed": spread(
            [(d.listed_at - d.sent_at).total_seconds() for d in recorded if d.listed_at]
        ),
    }
    return {name: figures for name, figures in found.items() if figures}
