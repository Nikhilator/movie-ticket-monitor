"""SQLite connection helpers and schema migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1


def connect(database_path: Path | str) -> sqlite3.Connection:
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30, isolation_level="DEFERRED", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def init_db(database_path: Path | str) -> None:
    with connect(database_path) as db:
        version = int(db.execute("PRAGMA user_version").fetchone()[0])
        if version < 1:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS watch_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL CHECK(platform IN ('bookmyshow', 'district')),
                    source_url TEXT NOT NULL,
                    normalized_url TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'OK',
                    last_check_at TEXT,
                    last_success_at TEXT,
                    last_detected_change TEXT,
                    last_error TEXT,
                    next_check_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS watch_filters (
                    watch_item_id INTEGER PRIMARY KEY REFERENCES watch_items(id) ON DELETE CASCADE,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    theatres_json TEXT NOT NULL DEFAULT '[]',
                    screens_json TEXT NOT NULL DEFAULT '[]',
                    time_start TEXT,
                    time_end TEXT,
                    exact_times_json TEXT NOT NULL DEFAULT '[]',
                    rows_expression TEXT NOT NULL DEFAULT '',
                    seat_min INTEGER,
                    seat_max INTEGER,
                    min_consecutive INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS showtimes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    watch_item_id INTEGER NOT NULL REFERENCES watch_items(id) ON DELETE CASCADE,
                    provider_show_id TEXT NOT NULL,
                    movie_title TEXT NOT NULL,
                    theatre_name TEXT NOT NULL,
                    theatre_id TEXT NOT NULL DEFAULT '',
                    screen_name TEXT NOT NULL DEFAULT '',
                    show_date TEXT NOT NULL,
                    show_time TEXT NOT NULL,
                    booking_url TEXT NOT NULL,
                    fallback_url TEXT NOT NULL,
                    deep_link TEXT,
                    available INTEGER NOT NULL DEFAULT 0,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    UNIQUE(watch_item_id, provider_show_id, theatre_id, theatre_name, show_date, show_time)
                );

                CREATE TABLE IF NOT EXISTS availability_current (
                    showtime_id INTEGER PRIMARY KEY REFERENCES showtimes(id) ON DELETE CASCADE,
                    rows_json TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    has_any INTEGER NOT NULL DEFAULT 0,
                    verified INTEGER NOT NULL DEFAULT 1,
                    checked_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS availability_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    showtime_id INTEGER NOT NULL REFERENCES showtimes(id) ON DELETE CASCADE,
                    rows_json TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    has_any INTEGER NOT NULL DEFAULT 0,
                    verified INTEGER NOT NULL DEFAULT 1,
                    captured_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_snapshots_captured_at ON availability_snapshots(captured_at);
                CREATE INDEX IF NOT EXISTS idx_snapshots_showtime ON availability_snapshots(showtime_id, captured_at);

                CREATE TABLE IF NOT EXISTS alert_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    watch_item_id INTEGER NOT NULL REFERENCES watch_items(id) ON DELETE CASCADE,
                    showtime_id INTEGER NOT NULL REFERENCES showtimes(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL,
                    state_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    delivery_status TEXT NOT NULL DEFAULT 'pending',
                    response_code INTEGER,
                    delivery_error TEXT,
                    created_at TEXT NOT NULL,
                    delivered_at TEXT,
                    UNIQUE(watch_item_id, showtime_id, event_type, state_hash)
                );
                CREATE INDEX IF NOT EXISTS idx_alerts_created_at ON alert_events(created_at DESC);

                CREATE TABLE IF NOT EXISTS check_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    watch_item_id INTEGER NOT NULL REFERENCES watch_items(id) ON DELETE CASCADE,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    http_status INTEGER,
                    duration_ms INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_check_runs_watch ON check_runs(watch_item_id, started_at DESC);
                PRAGMA user_version = 1;
                """
            )
        elif version != SCHEMA_VERSION:
            raise RuntimeError(f"Unsupported database schema version {version}; expected {SCHEMA_VERSION}")
