"""Provider-neutral web parsing primitives.

The commercial sites change their HTML and embedded state independently. This module
keeps the tolerant JSON/HTML extraction in one place; the two provider modules only
define host validation, headers, and provider-specific link conventions.
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Iterable
from urllib.parse import urljoin, urlsplit

import httpx

from ..models import AvailabilitySnapshot, LinkCandidates, ProviderError, Showtime
from ..utils import normalize_rows, parse_date, parse_time

LOGGER = logging.getLogger(__name__)


class _DocumentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[tuple[str, str]] = []
        self.meta: dict[str, str] = {}
        self.title = ""
        self._script_type = ""
        self._in_script = False
        self._script_buffer: list[str] = []
        self._in_title = False
        self._title_buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): value or "" for key, value in attrs}
        if tag.lower() == "script":
            self._script_type = attributes.get("type", "")
            self._in_script = True
            self._script_buffer = []
        elif tag.lower() == "meta":
            key = attributes.get("property") or attributes.get("name")
            if key and attributes.get("content"):
                self.meta[key.lower()] = attributes["content"]
        elif tag.lower() == "title":
            self._in_title = True
            self._title_buffer = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_buffer.append(data)
        if self._in_title:
            self._title_buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            self.scripts.append((self._script_type, "".join(self._script_buffer)))
            self._script_type = ""
            self._in_script = False
            self._script_buffer = []
        elif tag.lower() == "title":
            self.title = " ".join("".join(self._title_buffer).split())
            self._in_title = False


@dataclass(frozen=True)
class Document:
    url: str
    html: str
    title: str
    meta: dict[str, str]
    json_objects: list[Any]


def _json_values(text: str) -> Iterable[Any]:
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", text):
        try:
            value, _ = decoder.raw_decode(text[match.start() :])
        except json.JSONDecodeError:
            continue
        yield value


def parse_document(html: str, url: str) -> Document:
    parser = _DocumentParser()
    parser.feed(html)
    objects: list[Any] = []
    for script_type, content in parser.scripts:
        text = content.strip()
        if not text:
            continue
        if "json" in script_type.lower():
            try:
                objects.append(json.loads(text))
            except json.JSONDecodeError:
                objects.extend(_json_values(text))
        else:
            objects.extend(_json_values(text))
    return Document(url=url, html=html, title=parser.title, meta=parser.meta, json_objects=objects)


def walk_dicts(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_dicts(child)


def first_value(data: dict[str, Any], keys: Iterable[str], default: Any = None) -> Any:
    normalized = {str(key).replace("_", "").lower(): value for key, value in data.items()}
    for key in keys:
        value = normalized.get(key.replace("_", "").lower())
        if value not in (None, "", []):
            return value
    return default


def _text_value(value: Any) -> str:
    if isinstance(value, dict):
        return str(first_value(value, ("name", "title", "label", "value"), ""))
    return str(value or "").strip()


def _parse_datetime(value: Any) -> tuple[Any, Any]:
    text = _text_value(value)
    if "T" in text:
        date_part, time_part = text.split("T", 1)
        return parse_date(date_part), parse_time(time_part)
    return parse_date(text), parse_time(text)


def _row_map(value: Any) -> dict[str, list[int]]:
    if isinstance(value, dict):
        direct: dict[str, list[int]] = {}
        for raw_row, raw_seats in value.items():
            if re.fullmatch(r"[A-Za-z]{1,3}", str(raw_row).strip()) and isinstance(raw_seats, (list, tuple)):
                seats: list[int] = []
                for item in raw_seats:
                    if isinstance(item, dict):
                        item = first_value(item, ("seat", "seatNumber", "number", "id"))
                    try:
                        seats.append(int(item))
                    except (TypeError, ValueError):
                        pass
                if seats:
                    direct[str(raw_row).upper()] = seats
        if direct:
            return normalize_rows(direct)
        for key in ("seatMap", "seat_map", "availableSeats", "available_seats", "availability", "rows", "seats"):
            nested = first_value(value, (key,))
            result = _row_map(nested)
            if result:
                return result
        return {}
    if isinstance(value, list):
        result: dict[str, list[int]] = {}
        for item in value:
            if not isinstance(item, dict):
                continue
            row = first_value(item, ("row", "rowName", "rowLabel", "section"))
            seat = first_value(item, ("seat", "seatNumber", "number", "seatNo"))
            if row is not None and seat is not None:
                try:
                    result.setdefault(_text_value(row).upper(), []).append(int(seat))
                except (TypeError, ValueError):
                    continue
        return normalize_rows(result)
    return {}


def extract_rows(document: Document, payloads: Iterable[dict[str, Any]] | None = None) -> dict[str, list[int]]:
    for payload in payloads or []:
        result = _row_map(payload)
        if result:
            return result
    for obj in document.json_objects:
        for payload in walk_dicts(obj):
            result = _row_map(payload)
            if result:
                return result
    patterns = [
        r"(?:availableSeats|available_seats|seatMap|seat_map)\s*[:=]\s*(\{.*?\})",
        r"(?:rows)\s*[:=]\s*(\{.*?\})",
    ]
    for pattern in patterns:
        match = re.search(pattern, document.html, re.IGNORECASE | re.DOTALL)
        if match:
            try:
                result = _row_map(json.loads(match.group(1)))
            except json.JSONDecodeError:
                result = {}
            if result:
                return result
    return {}


def _bool_value(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.casefold().strip()
        if lowered in {"true", "yes", "available", "open", "book now", "1"}:
            return True
        if lowered in {"false", "no", "sold out", "closed", "unavailable", "0"}:
            return False
    return None


class BaseWebProvider(ABC):
    platform: str
    default_user_agent = "LocalTicketMonitor/1.0 (+local use; conservative polling)"

    def __init__(self, *, user_agent: str = "", cookie: str = "", timeout: float = 20.0) -> None:
        self.user_agent = user_agent or self.default_user_agent
        self.cookie = cookie
        self.timeout = timeout

    @abstractmethod
    def accepts_url(self, url: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def source_kind(self, url: str) -> str:
        raise NotImplementedError

    @abstractmethod
    def links_for(self, showtime: Showtime, source_url: str) -> LinkCandidates:
        raise NotImplementedError

    def normalize_url(self, url: str) -> str:
        if not self.accepts_url(url):
            raise ProviderError("provider_mismatch", f"URL is not a supported {self.platform} URL")
        from ..utils import normalize_url

        return normalize_url(url)

    def _headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-IN,en;q=0.9",
            "Cache-Control": "no-cache",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie
        return headers

    def fetch_document(self, url: str) -> Document:
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=True, headers=self._headers()) as client:
                response = client.get(url)
        except httpx.HTTPError as exc:
            raise ProviderError("network_error", f"{self.platform} request failed: {exc}", retryable=True) from exc
        body_lower = response.text[:20000].casefold()
        if response.status_code in {401, 403, 429} or any(
            marker in body_lower for marker in ("cloudflare", "captcha", "access denied", "verify you are human")
        ):
            raise ProviderError(
                "blocked", f"{self.platform} blocked or rate-limited the request (HTTP {response.status_code})",
                response.status_code, retryable=False,
            )
        if response.status_code >= 500:
            raise ProviderError(
                "provider_error", f"{self.platform} returned HTTP {response.status_code}", response.status_code, True
            )
        if response.status_code >= 400:
            raise ProviderError(
                "http_error", f"{self.platform} returned HTTP {response.status_code}", response.status_code, False
            )
        return parse_document(response.text, str(response.url))

    def _candidate_payloads(self, document: Document) -> Iterable[dict[str, Any]]:
        for obj in document.json_objects:
            yield from walk_dicts(obj)

    def discover_showtimes(self, source_url: str) -> list[Showtime]:
        document = self.fetch_document(source_url)
        result: list[Showtime] = []
        seen: set[str] = set()
        default_movie = document.meta.get("og:title") or document.title or "Unknown movie"
        for payload in self._candidate_payloads(document):
            raw_date = first_value(payload, ("showDate", "show_date", "date", "scheduleDate"))
            raw_time = first_value(payload, ("showTime", "show_time", "time", "startTime"))
            date_value, time_value = _parse_datetime(first_value(payload, ("startDate",), ""))
            show_date = parse_date(raw_date) or date_value
            show_time = parse_time(raw_time) or time_value
            if not show_date or not show_time:
                continue
            location = first_value(payload, ("theatre", "cinema", "venue", "location"), "")
            theatre_name = _text_value(
                first_value(payload, ("theatreName", "cinemaName", "venueName"), location)
            )
            if not theatre_name:
                continue
            movie_title = _text_value(
                first_value(payload, ("movieTitle", "movieName", "filmName", "movie", "title"), default_movie)
            )
            theatre_id = _text_value(first_value(payload, ("theatreId", "cinemaId", "venueId", "locationId"), ""))
            screen = _text_value(first_value(payload, ("screen", "screenName", "screenFormat", "format"), ""))
            provider_id = _text_value(
                first_value(payload, ("showId", "show_id", "sessionId", "session_id", "eventId", "id"), "")
            )
            booking_url = _text_value(
                first_value(payload, ("seatLayoutUrl", "seat_layout_url", "bookingUrl", "bookingURL", "url"), source_url)
            )
            booking_url = urljoin(document.url, booking_url)
            available_hint = _bool_value(first_value(payload, ("available", "isAvailable", "status"), False)) is True
            embedded_rows = _row_map(payload)
            if not provider_id:
                provider_id = f"{movie_title}|{theatre_name}|{show_date.isoformat()}|{show_time.isoformat(timespec='minutes')}"
            showtime = Showtime(
                provider_show_id=provider_id,
                movie_title=movie_title,
                theatre_name=theatre_name,
                theatre_id=theatre_id,
                screen_name=screen,
                show_date=show_date,
                show_time=show_time,
                booking_url=booking_url,
                fallback_url=source_url,
                deep_link=booking_url if self.source_kind(booking_url) == "seat_layout" else None,
                available_hint=available_hint or bool(embedded_rows),
                source_payload={"rows": embedded_rows, "payload": payload} if embedded_rows else {"payload": payload},
            )
            if showtime.key not in seen:
                result.append(showtime)
                seen.add(showtime.key)
        if not result:
            raise ProviderError(
                "unsupported_response",
                f"{self.platform} page contained no recognizable showtimes; provider selectors may need updating",
            )
        return result

    def fetch_availability(self, showtime: Showtime) -> AvailabilitySnapshot:
        embedded = showtime.source_payload.get("rows") if showtime.source_payload else None
        if embedded:
            return AvailabilitySnapshot(rows=normalize_rows(embedded), has_any=True, verified=True, source_url=showtime.booking_url)
        document = self.fetch_document(showtime.booking_url or showtime.fallback_url)
        rows = extract_rows(document)
        if rows:
            return AvailabilitySnapshot(rows=rows, has_any=True, verified=True, source_url=document.url)
        hint = showtime.available_hint
        status = "available" if hint else "sold_out_or_unknown"
        return AvailabilitySnapshot(rows={}, has_any=hint, verified=False, source_url=document.url, raw_status=status)

