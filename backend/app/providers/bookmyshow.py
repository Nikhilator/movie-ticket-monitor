"""BookMyShow adapter.

The adapter accepts the supported BMS URL families and delegates response extraction
to ``BaseWebProvider``. BMS has changed page payloads over time, so selectors are
deliberately centralized in the base parser and documented here for maintenance.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from ..models import LinkCandidates, Showtime
from .base import BaseWebProvider


class BookMyShowProvider(BaseWebProvider):
    platform = "bookmyshow"
    hosts = {"in.bookmyshow.com", "www.bookmyshow.com", "bookmyshow.com"}

    def accepts_url(self, url: str) -> bool:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in self.hosts:
            return False
        path = parsed.path.casefold()
        return any(part in path for part in ("/movies/", "/buytickets/", "/cinemas/", "/seat", "/booking")) or path == "/"

    def source_kind(self, url: str) -> str:
        path = urlsplit(url).path.casefold()
        return "seat_layout" if any(part in path for part in ("/seat", "/booking", "/buytickets/")) else "listing"

    def links_for(self, showtime: Showtime, source_url: str) -> LinkCandidates:
        direct = showtime.deep_link or showtime.booking_url
        fallback = showtime.fallback_url or source_url
        return LinkCandidates(direct=direct, fallback=fallback)
