"""Point-in-time fundamentals built from SEC EDGAR XBRL filings."""

from .edgar import EdgarClient
from .panel import as_of, fetch_facts, first_reported, latest, resolve_tags
from .revisions import headline_stats, period_summary, revision_events

__all__ = [
    "EdgarClient",
    "fetch_facts",
    "resolve_tags",
    "as_of",
    "latest",
    "first_reported",
    "revision_events",
    "period_summary",
    "headline_stats",
]
__version__ = "0.1.0"
