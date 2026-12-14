"""District by Zomato adapter with isolated URL and link handling."""

from __future__ import annotations

from urllib.parse import urlsplit

from ..models import LinkCandidates, Showtime
from .base import BaseWebProvider


class DistrictProvider(BaseWebProvider):
    platform = "district"
    hosts = {"district.in", "www.district.in"}

    def accepts_url(self, url: str) -> bool:
        parsed = urlsplit(url)
        return parsed.scheme in {"http", "https"} and parsed.hostname in self.hosts

    def source_kind(self, url: str) -> str:
        path = urlsplit(url).path.casefold()
        return "seat_layout" if any(part in path for part in ("/seat", "/booking", "/checkout")) else "listing"

    def links_for(self, showtime: Showtime, source_url: str) -> LinkCandidates:
        direct = showtime.deep_link or showtime.booking_url
        fallback = showtime.fallback_url or source_url
        return LinkCandidates(direct=direct, fallback=fallback)
