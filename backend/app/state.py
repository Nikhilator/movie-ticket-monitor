"""Transactional availability state-diffing and alert event creation."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any

from .filters import filter_rows, has_consecutive_seats, showtime_matches
from .models import AlertEvent, AvailabilitySnapshot, Showtime
from .notifications import NtfyClient, event_payload
from .utils import diff_rows, iso_utc, json_dumps, json_loads, normalize_rows, state_hash, utc_now


def _filtered_rows(rows: dict[str, list[int]], watch: dict[str, Any]) -> dict[str, list[int]]:
    return filter_rows(rows, watch["rows"], watch["seat_min"], watch["seat_max"])


def _has_matching_availability(rows: dict[str, list[int]], snapshot: AvailabilitySnapshot, watch: dict[str, Any]) -> bool:
    filtered = _filtered_rows(rows, watch)
    has_constraints = bool(watch["rows"].strip()) or watch["seat_min"] is not None or watch["seat_max"] is not None
    if filtered:
        return has_consecutive_seats(filtered, watch["min_consecutive"])
    return snapshot.has_any and not has_constraints and watch["min_consecutive"] <= 1


def _event_for(
    *,
    event_type: str,
    watch: dict[str, Any],
    showtime_id: int,
    showtime: Showtime,
    opened: dict[str, list[int]],
    verified: bool,
) -> AlertEvent:
    opened = normalize_rows(opened)
    digest = state_hash(
        watch["id"],
        showtime.key,
        event_type,
        opened,
        watch["rows"],
        watch["seat_min"],
        watch["seat_max"],
        watch["min_consecutive"],
    )
    return AlertEvent(
        event_type=event_type,
        watch_item_id=watch["id"],
        showtime_id=showtime_id,
        movie_title=showtime.movie_title,
        theatre_name=showtime.theatre_name,
        screen_name=showtime.screen_name,
        show_date=showtime.show_date,
        show_time=showtime.show_time,
        new_rows=opened,
        verified=verified,
        booking_url=showtime.booking_url,
        fallback_url=showtime.fallback_url,
        platform=watch["platform"],
        state_hash=digest,
    )


def process_snapshot(
    db: sqlite3.Connection,
    *,
    watch: dict[str, Any],
    showtime_id: int,
    showtime: Showtime,
    snapshot: AvailabilitySnapshot,
    is_new_showtime: bool,
    retention_days: int = 7,
    notifier: NtfyClient | None = None,
) -> list[AlertEvent]:
    """Persist a snapshot and create at most one logical event in one transaction.

    The previous state is read, diffed, and replaced before the transaction commits.
    ntfy is called only after commit, so a failed notification can never roll back a
    valid availability state or cause a second diff on retry.
    """

    now_dt = utc_now()
    now = iso_utc(now_dt)
    current_rows = normalize_rows(snapshot.rows)
    pending: list[AlertEvent] = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous_row = db.execute(
            "SELECT rows_json, has_any FROM availability_current WHERE showtime_id=?", (showtime_id,)
        ).fetchone()
        previous_rows = json_loads(previous_row["rows_json"], {}) if previous_row else {}
        previous_has_any = bool(previous_row["has_any"]) if previous_row else False
        current_filtered = _filtered_rows(current_rows, watch)
        matches_current = _has_matching_availability(current_rows, snapshot, watch)
        delta = diff_rows(current_rows, previous_rows)
        delta_filtered = _filtered_rows(delta, watch)
        new_row_names = set(delta_filtered) - set(previous_rows)

        event: AlertEvent | None = None
        if matches_current and is_new_showtime:
            event = _event_for(
                event_type="new_showtime",
                watch=watch,
                showtime_id=showtime_id,
                showtime=showtime,
                opened=current_filtered or current_rows,
                verified=snapshot.verified,
            )
        elif matches_current and not previous_has_any and snapshot.has_any:
            event = _event_for(
                event_type="reopened_showtime",
                watch=watch,
                showtime_id=showtime_id,
                showtime=showtime,
                opened=current_filtered or current_rows,
                verified=snapshot.verified,
            )
        elif delta_filtered and has_consecutive_seats(current_filtered, watch["min_consecutive"]):
            event = _event_for(
                event_type="rows_unblocked" if new_row_names else "seats_unblocked",
                watch=watch,
                showtime_id=showtime_id,
                showtime=showtime,
                opened=delta_filtered,
                verified=snapshot.verified,
            )

        fingerprint = state_hash(current_rows, snapshot.has_any, snapshot.verified)
        db.execute(
            """
            INSERT INTO availability_snapshots(showtime_id, rows_json, fingerprint, has_any, verified, captured_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (showtime_id, json_dumps(current_rows), fingerprint, int(snapshot.has_any), int(snapshot.verified), now),
        )
        db.execute(
            """
            INSERT INTO availability_current(showtime_id, rows_json, fingerprint, has_any, verified, checked_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(showtime_id) DO UPDATE SET rows_json=excluded.rows_json, fingerprint=excluded.fingerprint,
                has_any=excluded.has_any, verified=excluded.verified, checked_at=excluded.checked_at
            """,
            (showtime_id, json_dumps(current_rows), fingerprint, int(snapshot.has_any), int(snapshot.verified), now),
        )
        db.execute("UPDATE showtimes SET available=? WHERE id=?", (int(snapshot.has_any), showtime_id))
        cutoff = iso_utc(now_dt - timedelta(days=retention_days))
        db.execute("DELETE FROM availability_snapshots WHERE captured_at < ?", (cutoff,))

        if event:
            payload = event_payload(event)
            cursor = db.execute(
                """
                INSERT OR IGNORE INTO alert_events
                    (watch_item_id, showtime_id, event_type, state_hash, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.watch_item_id,
                    event.showtime_id,
                    event.event_type,
                    event.state_hash,
                    json_dumps(payload),
                    now,
                ),
            )
            if cursor.rowcount:
                pending.append(event)
                db.execute(
                    "UPDATE watch_items SET last_detected_change=?, updated_at=? WHERE id=?",
                    (f"{event.event_type}: {', '.join(sorted(event.new_rows)) or 'availability'}", now, watch["id"]),
                )

    if notifier:
        for event in pending:
            _deliver_event(db, notifier, event)
    return pending


def _deliver_event(db: sqlite3.Connection, notifier: NtfyClient, event: AlertEvent) -> None:
    try:
        status, _ = notifier.send_alert(event)
    except Exception as exc:  # delivery failure must not corrupt the committed state
        with db:
            db.execute(
                """
                UPDATE alert_events SET delivery_status='failed', delivery_error=?
                WHERE watch_item_id=? AND showtime_id=? AND event_type=? AND state_hash=?
                """,
                (str(exc)[:1000], event.watch_item_id, event.showtime_id, event.event_type, event.state_hash),
            )
        return
    with db:
        db.execute(
            """
            UPDATE alert_events SET delivery_status='delivered', response_code=?, delivered_at=?
            WHERE watch_item_id=? AND showtime_id=? AND event_type=? AND state_hash=?
            """,
            (status, iso_utc(), event.watch_item_id, event.showtime_id, event.event_type, event.state_hash),
        )

