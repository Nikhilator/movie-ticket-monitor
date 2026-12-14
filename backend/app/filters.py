"""Watchlist filter parsing and matching."""

from __future__ import annotations

import re
from datetime import date, time
from typing import Iterable

from .models import Showtime
from .utils import has_consecutive_seats


def row_sort_key(row: str) -> tuple[int, str]:
    return (len(row), row)


def expand_row_filter(expression: str) -> set[str] | None:
    """Return allowed rows; None means every row."""

    expression = (expression or "").strip().upper()
    if not expression or expression in {"*", "ALL", "ANY"}:
        return None
    allowed: set[str] = set()
    for token in re.split(r"[,\s]+", expression):
        if not token:
            continue
        if re.fullmatch(r"[A-Z]+-[A-Z]+", token):
            start, end = token.split("-", 1)
            if len(start) == len(end) == 1:
                low, high = sorted((ord(start), ord(end)))
                allowed.update(chr(value) for value in range(low, high + 1))
            else:
                allowed.update((start, end))
        else:
            allowed.add(token)
    return allowed


def filter_rows(
    rows: dict[str, list[int]],
    row_expression: str,
    seat_min: int | None,
    seat_max: int | None,
) -> dict[str, list[int]]:
    allowed = expand_row_filter(row_expression)
    result: dict[str, list[int]] = {}
    for row, seats in rows.items():
        if allowed is not None and row not in allowed:
            continue
        filtered = [
            seat for seat in seats if (seat_min is None or seat >= seat_min) and (seat_max is None or seat <= seat_max)
        ]
        if filtered:
            result[row] = filtered
    return result


def theatre_matches(showtime: Showtime, theatres: Iterable[str]) -> bool:
    values = [item.strip().casefold() for item in theatres if item.strip()]
    if not values:
        return True
    haystacks = {showtime.theatre_name.casefold(), showtime.theatre_id.casefold()}
    return any(expected in haystack for expected in values for haystack in haystacks)


def screen_matches(showtime: Showtime, screens: Iterable[str]) -> bool:
    values = [item.strip().casefold() for item in screens if item.strip()]
    if not values:
        return True
    screen = showtime.screen_name.casefold()
    return any(value in screen for value in values)


def time_matches(showtime: Showtime, start: time | None, end: time | None, exact: Iterable[time]) -> bool:
    if exact:
        current = showtime.show_time.replace(second=0, microsecond=0)
        if current not in {item.replace(second=0, microsecond=0) for item in exact}:
            return False
    if start and showtime.show_time < start:
        return False
    if end and showtime.show_time > end:
        return False
    return True


def showtime_matches(
    showtime: Showtime,
    start_date: date,
    end_date: date,
    theatres: Iterable[str],
    screens: Iterable[str],
    time_start: time | None,
    time_end: time | None,
    exact_times: Iterable[time],
) -> bool:
    return (
        start_date <= showtime.show_date <= end_date
        and theatre_matches(showtime, theatres)
        and screen_matches(showtime, screens)
        and time_matches(showtime, time_start, time_end, exact_times)
    )


def availability_matches(
    rows: dict[str, list[int]],
    row_expression: str,
    seat_min: int | None,
    seat_max: int | None,
    minimum_consecutive: int,
) -> dict[str, list[int]]:
    filtered = filter_rows(rows, row_expression, seat_min, seat_max)
    return filtered if has_consecutive_seats(filtered, minimum_consecutive) else {}
