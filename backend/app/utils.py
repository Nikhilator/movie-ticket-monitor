"""Time, JSON, URL, and seat-map helpers."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, time, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def iso_utc(value: datetime | None = None) -> str:
    value = value or utc_now()
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def ist_text(value: str | datetime | None, include_seconds: bool = False) -> str | None:
    if value is None:
        return None
    parsed = parse_iso(value) if isinstance(value, str) else value
    if parsed is None:
        return None
    parsed = parsed.astimezone(IST)
    fmt = "%d %b %Y, %I:%M:%S %p IST" if include_seconds else "%d %b %Y, %I:%M %p IST"
    return parsed.strftime(fmt)


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def state_hash(*parts: Any) -> str:
    material = "|".join(json_dumps(part) if isinstance(part, (dict, list)) else str(part) for part in parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def normalize_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith(("utm_", "fbclid", "gclid", "referrer"))
    ]
    path = parsed.path or "/"
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, urlencode(query), ""))


def normalize_rows(rows: dict[str, list[int]] | None) -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    for raw_row, raw_seats in (rows or {}).items():
        row = str(raw_row).strip().upper()
        if not row:
            continue
        seats: set[int] = set()
        for raw_seat in raw_seats or []:
            try:
                seat = int(raw_seat)
            except (TypeError, ValueError):
                continue
            if seat > 0:
                seats.add(seat)
        result[row] = sorted(seats)
    return dict(sorted(result.items()))


def diff_rows(current: dict[str, list[int]], previous: dict[str, list[int]]) -> dict[str, list[int]]:
    previous_sets = {row: set(seats) for row, seats in previous.items()}
    return {
        row: sorted(set(seats) - previous_sets.get(row, set()))
        for row, seats in current.items()
        if set(seats) - previous_sets.get(row, set())
    }


def consecutive_runs(seats: list[int]) -> list[list[int]]:
    unique = sorted(set(seats))
    if not unique:
        return []
    runs: list[list[int]] = [[unique[0]]]
    for seat in unique[1:]:
        if seat == runs[-1][-1] + 1:
            runs[-1].append(seat)
        else:
            runs.append([seat])
    return runs


def has_consecutive_seats(rows: dict[str, list[int]], minimum: int) -> bool:
    return any(len(run) >= minimum for seats in rows.values() for run in consecutive_runs(seats))


def parse_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%b %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    match = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", text)
    if match:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return None


def parse_time(value: Any) -> time | None:
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if not value:
        return None
    text = str(value).strip().upper().replace(".", ":")
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I %p"):
        try:
            return datetime.strptime(text, fmt).time().replace(second=0, microsecond=0)
        except ValueError:
            continue
    match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?\b", text)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = match.group(3)
    if meridiem == "PM" and hour < 12:
        hour += 12
    if meridiem == "AM" and hour == 12:
        hour = 0
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return time(hour, minute)
    return None
