-- Canonical initial schema. backend.app.db.init_db applies the same migration
-- automatically and sets PRAGMA user_version=1.
CREATE TABLE watch_items (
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

CREATE TABLE watch_filters (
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

CREATE TABLE showtimes (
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

CREATE TABLE availability_current (
    showtime_id INTEGER PRIMARY KEY REFERENCES showtimes(id) ON DELETE CASCADE,
    rows_json TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    has_any INTEGER NOT NULL DEFAULT 0,
    verified INTEGER NOT NULL DEFAULT 1,
    checked_at TEXT NOT NULL
);

CREATE TABLE availability_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    showtime_id INTEGER NOT NULL REFERENCES showtimes(id) ON DELETE CASCADE,
    rows_json TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    has_any INTEGER NOT NULL DEFAULT 0,
    verified INTEGER NOT NULL DEFAULT 1,
    captured_at TEXT NOT NULL
);

CREATE TABLE alert_events (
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

CREATE TABLE check_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    watch_item_id INTEGER NOT NULL REFERENCES watch_items(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    http_status INTEGER,
    duration_ms INTEGER NOT NULL DEFAULT 0
);
