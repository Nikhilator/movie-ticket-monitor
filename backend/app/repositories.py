"""Persistence operations kept separate from HTTP and provider code."""

from __future__ import annotations

import sqlite3
from datetime import date, time
from typing import Any

from .models import WatchItemFields
from .utils import iso_utc, json_dumps, json_loads, normalize_url, utc_now


def _time_text(value: time | None) -> str | None:
    return value.isoformat(timespec="minutes") if value else None


def _row_to_watch(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "platform": row["platform"],
        "source_url": row["source_url"],
        "normalized_url": row["normalized_url"],
        "label": row["label"],
        "enabled": bool(row["enabled"]),
        "status": row["status"],
        "last_check_at": row["last_check_at"],
        "last_success_at": row["last_success_at"],
        "last_detected_change": row["last_detected_change"],
        "last_error": row["last_error"],
        "next_check_at": row["next_check_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "start_date": date.fromisoformat(row["start_date"]),
        "end_date": date.fromisoformat(row["end_date"]),
        "theatres": json_loads(row["theatres_json"], []),
        "screens": json_loads(row["screens_json"], []),
        "time_start": time.fromisoformat(row["time_start"]) if row["time_start"] else None,
        "time_end": time.fromisoformat(row["time_end"]) if row["time_end"] else None,
        "exact_times": [time.fromisoformat(item) for item in json_loads(row["exact_times_json"], [])],
        "rows": row["rows_expression"],
        "seat_min": row["seat_min"],
        "seat_max": row["seat_max"],
        "min_consecutive": row["min_consecutive"],
    }


def get_watch(db: sqlite3.Connection, watch_id: int) -> dict[str, Any] | None:
    row = db.execute(
        """
        SELECT w.*, f.start_date, f.end_date, f.theatres_json, f.screens_json, f.time_start,
               f.time_end, f.exact_times_json, f.rows_expression, f.seat_min, f.seat_max,
               f.min_consecutive
        FROM watch_items w JOIN watch_filters f ON f.watch_item_id = w.id
        WHERE w.id = ?
        """,
        (watch_id,),
    ).fetchone()
    return _row_to_watch(row) if row else None


def list_watches(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT w.*, f.start_date, f.end_date, f.theatres_json, f.screens_json, f.time_start,
               f.time_end, f.exact_times_json, f.rows_expression, f.seat_min, f.seat_max,
               f.min_consecutive
        FROM watch_items w JOIN watch_filters f ON f.watch_item_id = w.id
        ORDER BY w.created_at DESC
        """
    ).fetchall()
    return [_row_to_watch(row) for row in rows]


def create_watch(db: sqlite3.Connection, fields: WatchItemFields, normalized: str) -> int:
    now = iso_utc()
    with db:
        cursor = db.execute(
            """
            INSERT INTO watch_items
                (platform, source_url, normalized_url, label, enabled, status, created_at, updated_at, next_check_at)
            VALUES (?, ?, ?, ?, ?, 'OK', ?, ?, ?)
            """,
            (fields.platform, fields.source_url, normalized, fields.label, int(fields.enabled), now, now, now),
        )
        watch_id = int(cursor.lastrowid)
        db.execute(
            """
            INSERT INTO watch_filters
                (watch_item_id, start_date, end_date, theatres_json, screens_json, time_start, time_end,
                 exact_times_json, rows_expression, seat_min, seat_max, min_consecutive)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                watch_id,
                fields.start_date.isoformat(),
                fields.end_date.isoformat(),
                json_dumps(fields.theatres),
                json_dumps(fields.screens),
                _time_text(fields.time_start),
                _time_text(fields.time_end),
                json_dumps([_time_text(item) for item in fields.exact_times]),
                fields.rows,
                fields.seat_min,
                fields.seat_max,
                fields.min_consecutive,
            ),
        )
    return watch_id


def update_watch(db: sqlite3.Connection, watch_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
    current = get_watch(db, watch_id)
    if current is None:
        return None
    merged = {**current, **{key: value for key, value in values.items() if value is not None}}
    if merged["end_date"] < merged["start_date"]:
        raise ValueError("end_date must not be before start_date")
    if merged["seat_min"] is not None and merged["seat_max"] is not None and merged["seat_max"] < merged["seat_min"]:
        raise ValueError("seat_max must not be smaller than seat_min")
    now = iso_utc()
    with db:
        db.execute(
            """
            UPDATE watch_items SET source_url=?, normalized_url=COALESCE(?, normalized_url), label=?, enabled=?, updated_at=?
            WHERE id=?
            """,
            (
                merged["source_url"],
                values.get("_normalized_url"),
                merged["label"],
                int(merged["enabled"]),
                now,
                watch_id,
            ),
        )
        db.execute(
            """
            UPDATE watch_filters SET start_date=?, end_date=?, theatres_json=?, screens_json=?, time_start=?,
                time_end=?, exact_times_json=?, rows_expression=?, seat_min=?, seat_max=?, min_consecutive=?
            WHERE watch_item_id=?
            """,
            (
                merged["start_date"].isoformat(),
                merged["end_date"].isoformat(),
                json_dumps(merged["theatres"]),
                json_dumps(merged["screens"]),
                _time_text(merged["time_start"]),
                _time_text(merged["time_end"]),
                json_dumps([_time_text(item) for item in merged["exact_times"]]),
                merged["rows"],
                merged["seat_min"],
                merged["seat_max"],
                merged["min_consecutive"],
                watch_id,
            ),
        )
    return get_watch(db, watch_id)


def delete_watch(db: sqlite3.Connection, watch_id: int) -> bool:
    with db:
        cursor = db.execute("DELETE FROM watch_items WHERE id=?", (watch_id,))
    return cursor.rowcount > 0


def set_watch_check_state(
    db: sqlite3.Connection,
    watch_id: int,
    *,
    status: str,
    now: str,
    success: bool,
    error: str | None = None,
    change: str | None = None,
    next_check_at: str | None = None,
) -> None:
    with db:
        db.execute(
            """
            UPDATE watch_items
            SET status=?, last_check_at=?, last_success_at=CASE WHEN ? THEN ? ELSE last_success_at END,
                last_error=?, last_detected_change=COALESCE(?, last_detected_change),
                next_check_at=COALESCE(?, next_check_at), updated_at=?
            WHERE id=?
            """,
            (status, now, int(success), now, error, change, next_check_at, now, watch_id),
        )


def ensure_showtime(
    db: sqlite3.Connection,
    watch_id: int,
    showtime: Any,
    now: str,
) -> tuple[int, bool]:
    row = db.execute(
        """
        SELECT id FROM showtimes WHERE watch_item_id=? AND provider_show_id=? AND theatre_id=?
            AND theatre_name=? AND show_date=? AND show_time=?
        """,
        (
            watch_id,
            showtime.provider_show_id,
            showtime.theatre_id,
            showtime.theatre_name,
            showtime.show_date.isoformat(),
            showtime.show_time.isoformat(timespec="minutes"),
        ),
    ).fetchone()
    if row:
        showtime_id = int(row["id"])
        with db:
            db.execute(
                """
                UPDATE showtimes SET movie_title=?, screen_name=?, booking_url=?, fallback_url=?, deep_link=?,
                    last_seen_at=? WHERE id=?
                """,
                (
                    showtime.movie_title,
                    showtime.screen_name,
                    showtime.booking_url,
                    showtime.fallback_url,
                    showtime.deep_link,
                    now,
                    showtime_id,
                ),
            )
        return showtime_id, False
    with db:
        cursor = db.execute(
            """
            INSERT INTO showtimes
                (watch_item_id, provider_show_id, movie_title, theatre_name, theatre_id, screen_name, show_date,
                 show_time, booking_url, fallback_url, deep_link, first_seen_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                watch_id,
                showtime.provider_show_id,
                showtime.movie_title,
                showtime.theatre_name,
                showtime.theatre_id,
                showtime.screen_name,
                showtime.show_date.isoformat(),
                showtime.show_time.isoformat(timespec="minutes"),
                showtime.booking_url,
                showtime.fallback_url,
                showtime.deep_link,
                now,
                now,
            ),
        )
    return int(cursor.lastrowid), True


def list_showtimes(db: sqlite3.Connection, watch_id: int) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT s.*, c.rows_json, c.has_any, c.verified, c.checked_at, c.fingerprint
        FROM showtimes s LEFT JOIN availability_current c ON c.showtime_id=s.id
        WHERE s.watch_item_id=? ORDER BY s.show_date, s.show_time, s.theatre_name
        """,
        (watch_id,),
    ).fetchall()
    result = []
    for row in rows:
        result.append(
            {
                "id": row["id"],
                "provider_show_id": row["provider_show_id"],
                "movie_title": row["movie_title"],
                "theatre_name": row["theatre_name"],
                "theatre_id": row["theatre_id"],
                "screen_name": row["screen_name"],
                "show_date": row["show_date"],
                "show_time": row["show_time"],
                "booking_url": row["booking_url"],
                "fallback_url": row["fallback_url"],
                "deep_link": row["deep_link"],
                "available": bool(row["available"]),
                "rows": json_loads(row["rows_json"], {}) if row["rows_json"] else {},
                "has_any": bool(row["has_any"]) if row["has_any"] is not None else False,
                "verified": bool(row["verified"]) if row["verified"] is not None else False,
                "checked_at": row["checked_at"],
            }
        )
    return result


def list_alerts(db: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT a.*, w.platform, s.movie_title, s.theatre_name, s.screen_name, s.show_date, s.show_time
        FROM alert_events a JOIN watch_items w ON w.id=a.watch_item_id
        JOIN showtimes s ON s.id=a.showtime_id ORDER BY a.created_at DESC LIMIT ?
        """,
        (max(1, min(limit, 500)),),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "watch_item_id": row["watch_item_id"],
            "showtime_id": row["showtime_id"],
            "platform": row["platform"],
            "event_type": row["event_type"],
            "payload": json_loads(row["payload_json"], {}),
            "delivery_status": row["delivery_status"],
            "response_code": row["response_code"],
            "delivery_error": row["delivery_error"],
            "created_at": row["created_at"],
            "delivered_at": row["delivered_at"],
            "movie_title": row["movie_title"],
            "theatre_name": row["theatre_name"],
            "screen_name": row["screen_name"],
            "show_date": row["show_date"],
            "show_time": row["show_time"],
        }
        for row in rows
    ]


def list_check_runs(db: sqlite3.Connection, watch_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
    query = "SELECT * FROM check_runs"
    args: list[Any] = []
    if watch_id is not None:
        query += " WHERE watch_item_id=?"
        args.append(watch_id)
    query += " ORDER BY started_at DESC LIMIT ?"
    args.append(max(1, min(limit, 500)))
    return [dict(row) for row in db.execute(query, args).fetchall()]
