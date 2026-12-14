"""Offline end-to-end state-diff and ntfy verification.

This uses a local HTTP server as ntfy, so it is safe to run without contacting
the public ntfy service or either ticket provider.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
from datetime import date, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Make the documented `python verification/simulate_availability.py` invocation
# work without requiring an editable package installation.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from backend.app.config import Settings
from backend.app.db import connect, init_db
from backend.app.models import AvailabilitySnapshot, Showtime, WatchItemFields
from backend.app.notifications import NtfyClient, companion_uri
from backend.app.repositories import create_watch, ensure_showtime, get_watch
from backend.app.state import process_snapshot


class MockNtfyHandler(BaseHTTPRequestHandler):
    messages: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        size = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(size).decode("utf-8")
        self.messages.append({"path": self.path, "headers": dict(self.headers), "body": body})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"id":"mock-message"}')

    def log_message(self, *_args) -> None:
        return


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def run(database_path: Path) -> dict:
    init_db(database_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockNtfyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = Settings(
            host="127.0.0.1", port=8000, database_path=database_path, poll_interval_seconds=120,
            poll_jitter_seconds=15, snapshot_retention_days=7, request_timeout_seconds=5, log_level="INFO",
            ntfy_server_url=f"http://127.0.0.1:{server.server_port}", ntfy_topic="local-test",
            ntfy_access_token="", bms_user_agent="", bms_cookie="", district_user_agent="",
            district_cookie="", public_base_url="http://127.0.0.1:8000",
        )
        notifier = NtfyClient(settings)
        with connect(database_path) as db:
            fields = WatchItemFields(
                platform="bookmyshow",
                source_url="https://in.bookmyshow.com/buytickets/example/ET1",
                label="BMS simulator",
                start_date=date(2026, 12, 15), end_date=date(2026, 12, 17),
                min_consecutive=2,
            )
            watch_id = create_watch(db, fields, fields.source_url)
            watch = get_watch(db, watch_id)
            showtime = Showtime(
                provider_show_id="bms-sim-1", movie_title="Simulation Film", theatre_name="PVR Simulator",
                theatre_id="pvr-sim", screen_name="IMAX", show_date=date(2026, 12, 15), show_time=time(19, 0),
                booking_url="https://in.bookmyshow.com/buytickets/example/ET1/show-1",
                fallback_url=fields.source_url,
            )
            showtime_id, is_new = ensure_showtime(db, watch_id, showtime, "2026-12-14T00:00:00Z")

            initial = process_snapshot(
                db, watch=watch, showtime_id=showtime_id, showtime=showtime,
                snapshot=AvailabilitySnapshot({row: [1, 2, 3] for row in "BCDEF"}, True),
                is_new_showtime=is_new, notifier=notifier,
            )
            assert_true(len(initial) == 1 and initial[0].event_type == "new_showtime", "initial opening must alert once")
            assert_true(len(MockNtfyHandler.messages) == 1, "initial opening must deliver one ntfy message")

            repeat = process_snapshot(
                db, watch=watch, showtime_id=showtime_id, showtime=showtime,
                snapshot=AvailabilitySnapshot({row: [1, 2, 3] for row in "BCDEF"}, True),
                is_new_showtime=False, notifier=notifier,
            )
            assert_true(not repeat, "identical availability must be deduplicated")
            assert_true(len(MockNtfyHandler.messages) == 1, "identical availability must not spam ntfy")

            row_a = process_snapshot(
                db, watch=watch, showtime_id=showtime_id, showtime=showtime,
                snapshot=AvailabilitySnapshot({"A": [7, 8], **{row: [1, 2, 3] for row in "BCDEF"}}, True),
                is_new_showtime=False, notifier=notifier,
            )
            assert_true(len(row_a) == 1 and row_a[0].event_type == "rows_unblocked", "row A must produce a row diff")
            assert_true(row_a[0].new_rows == {"A": [7, 8]}, "row A seats must be exact and verified")
            assert_true(len(MockNtfyHandler.messages) == 2, "row A must produce one additional ntfy message")
            assert_true("A" in MockNtfyHandler.messages[-1]["body"] and "7" in MockNtfyHandler.messages[-1]["body"], "ntfy must name row A and seats")

            duplicate_a = process_snapshot(
                db, watch=watch, showtime_id=showtime_id, showtime=showtime,
                snapshot=AvailabilitySnapshot({"A": [7, 8], **{row: [1, 2, 3] for row in "BCDEF"}}, True),
                is_new_showtime=False, notifier=notifier,
            )
            assert_true(not duplicate_a and len(MockNtfyHandler.messages) == 2, "row A repeat must be deduplicated")

            process_snapshot(
                db, watch=watch, showtime_id=showtime_id, showtime=showtime,
                snapshot=AvailabilitySnapshot({}, False), is_new_showtime=False, notifier=notifier,
            )
            reopened = process_snapshot(
                db, watch=watch, showtime_id=showtime_id, showtime=showtime,
                snapshot=AvailabilitySnapshot({"B": [1, 2], "C": [1, 2]}, True),
                is_new_showtime=False, notifier=notifier,
            )
            assert_true(len(reopened) == 1 and reopened[0].event_type == "reopened_showtime", "sold-out reopen must alert")

            district_action = companion_uri("district", "district://show/123", "https://www.district.in/movies/example", "District test")
            assert_true("platform=district" in district_action, "District companion URI must route as District")
            bms_action = companion_uri("bookmyshow", showtime.booking_url, showtime.fallback_url, "BMS test")
            assert_true("platform=bookmyshow" in bms_action, "BMS companion URI must route as BookMyShow")

            alert_count = db.execute("SELECT COUNT(*) FROM alert_events").fetchone()[0]
            delivered_count = db.execute("SELECT COUNT(*) FROM alert_events WHERE delivery_status='delivered'").fetchone()[0]
            assert_true(alert_count == 3 and delivered_count == 3, "three logical alerts must be persisted and delivered")
            assert_true(len(MockNtfyHandler.messages) == 3, "three expected BMS ntfy messages must be delivered")
            assert_true("ticketmonitor://open" in MockNtfyHandler.messages[0]["headers"].get("Actions", ""), "ntfy action must invoke companion app")
            return {
                "status": "passed",
                "database": str(database_path),
                "logical_alerts": alert_count,
                "delivered_messages": len(MockNtfyHandler.messages),
                "verified_row_diff": {"A": [7, 8]},
                "deep_link_routes": ["bookmyshow", "district"],
            }
    finally:
        server.shutdown()
        server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the offline availability and ntfy simulation")
    parser.add_argument("--database", type=Path, help="SQLite path; defaults to a temporary database")
    args = parser.parse_args()
    if args.database:
        result = run(args.database)
    else:
        with tempfile.TemporaryDirectory(prefix="ticket-monitor-") as directory:
            result = run(Path(directory) / "simulation.db")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
