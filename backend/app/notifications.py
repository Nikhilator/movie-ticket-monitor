"""ntfy delivery and Android companion action-link construction."""

from __future__ import annotations

import logging
from datetime import date, time
import unicodedata
from urllib.parse import urlencode

import httpx

from .config import Settings
from .models import AlertEvent

LOGGER = logging.getLogger(__name__)


def safe_header_value(value: object, fallback: str = "Ticket monitor") -> str:
    """Return an ASCII-safe HTTP header value.

    httpx intentionally encodes header strings as ASCII. Movie/theatre names and
    the test title may contain Unicode punctuation or local-language characters,
    so those values must be normalized before being sent as ntfy headers. The
    notification body remains UTF-8 and keeps the original text.
    """

    normalized = unicodedata.normalize("NFKD", str(value))
    result = normalized.encode("ascii", "ignore").decode("ascii").strip()
    return result or fallback


def companion_uri(platform: str, direct: str | None, fallback: str, label: str = "") -> str:
    query = urlencode(
        {
            "platform": platform,
            "deep_link": direct or "",
            "fallback": fallback,
            "label": label,
        }
    )
    return f"ticketmonitor://open?{query}"


def ist_show_text(show_date: date, show_time: time) -> str:
    return f"{show_date.strftime('%d %b %Y')} {show_time.strftime('%I:%M %p')} IST"


def event_payload(event: AlertEvent) -> dict:
    open_action = companion_uri(
        event.platform,
        event.booking_url,
        event.fallback_url,
        f"{event.movie_title} at {event.theatre_name}",
    )
    return {
        "platform": "BMS" if event.platform == "bookmyshow" else "District",
        "movie": event.movie_title,
        "theatre": event.theatre_name,
        "screen": event.screen_name or "Screen not reported",
        "date": event.show_date.isoformat(),
        "showtime_ist": ist_show_text(event.show_date, event.show_time),
        "event_type": event.event_type,
        "newly_opened_rows": sorted(event.new_rows),
        "verified_seats": {row: seats for row, seats in sorted(event.new_rows.items())},
        "verified": event.verified,
        "open_action_uri": open_action,
        "direct_link": event.booking_url,
        "fallback_link": event.fallback_url,
    }


def event_message(payload: dict) -> str:
    rows = payload["newly_opened_rows"]
    seat_text = ", ".join(f"{row}: {', '.join(map(str, payload['verified_seats'].get(row, [])))}" for row in rows)
    seats = seat_text if seat_text else "Seat numbers not exposed by provider"
    return (
        f"{payload['platform']} {payload['event_type'].replace('_', ' ')}\n"
        f"{payload['movie']} — {payload['theatre']} — {payload['screen']}\n"
        f"{payload['showtime_ist']}\n"
        f"New rows: {', '.join(rows) if rows else 'none'}\n"
        f"Verified seats: {seats}"
    )


class NtfyClient:
    def __init__(self, settings: Settings) -> None:
        self.server_url = settings.ntfy_server_url.rstrip("/")
        self.topic = settings.ntfy_topic.strip()
        self.access_token = settings.ntfy_access_token.strip()
        self.timeout = settings.request_timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.topic)

    def send(
        self,
        *,
        title: str,
        message: str,
        action_uri: str,
        tags: str = "ticket",
        action_label: str = "Open in app",
    ) -> tuple[int, str]:
        if not self.topic:
            raise RuntimeError("NTFY_TOPIC is not configured")
        headers = {
            "Title": safe_header_value(title),
            "Priority": "5",
            "Tags": safe_header_value(tags, "ticket"),
            "Actions": safe_header_value(f"view,{action_label},{action_uri}"),
            "Click": safe_header_value(action_uri),
            "Content-Type": "text/plain; charset=utf-8",
        }
        if self.access_token:
            headers["Authorization"] = safe_header_value(f"Bearer {self.access_token}")
        url = f"{self.server_url}/{self.topic}"
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
                response = client.post(url, content=message.encode("utf-8"), headers=headers)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"ntfy request failed: {exc}") from exc
        if response.status_code >= 400:
            raise RuntimeError(f"ntfy returned HTTP {response.status_code}: {response.text[:200]}")
        return response.status_code, response.text[:200]

    def send_alert(self, event: AlertEvent) -> tuple[int, str]:
        payload = event_payload(event)
        title = f"{payload['platform']}: {payload['movie']} seats opened"
        return self.send(
            title=title,
            message=event_message(payload),
            action_uri=payload["open_action_uri"],
            action_label=f"Open in {payload['platform']}",
        )

