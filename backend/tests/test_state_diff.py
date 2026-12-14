from datetime import date, time

from backend.app.db import connect, init_db
from backend.app.models import AvailabilitySnapshot, Showtime, WatchItemFields
from backend.app.repositories import create_watch, ensure_showtime, get_watch
from backend.app.state import process_snapshot


class RecordingNotifier:
    def __init__(self):
        self.events = []

    def send_alert(self, event):
        self.events.append(event)
        return 200, "ok"


def make_context(tmp_path):
    path = tmp_path / "monitor.db"
    init_db(path)
    db = connect(path)
    fields = WatchItemFields(
        platform="bookmyshow",
        source_url="https://in.bookmyshow.com/movies/test/movies/ET00000000",
        start_date=date(2026, 12, 15),
        end_date=date(2026, 12, 17),
        min_consecutive=2,
    )
    watch_id = create_watch(db, fields, fields.source_url)
    showtime = Showtime(
        provider_show_id="show-1",
        movie_title="Test Film",
        theatre_name="PVR Downtown",
        theatre_id="pvr-1",
        screen_name="IMAX",
        show_date=date(2026, 12, 15),
        show_time=time(19, 0),
        booking_url="https://in.bookmyshow.com/buytickets/show-1",
        fallback_url=fields.source_url,
    )
    showtime_id, is_new = ensure_showtime(db, watch_id, showtime, "2026-12-14T00:00:00Z")
    assert is_new
    return db, get_watch(db, watch_id), showtime, showtime_id


def test_initial_repeat_and_new_row_are_deduplicated(tmp_path):
    db, watch, showtime, showtime_id = make_context(tmp_path)
    notifier = RecordingNotifier()
    first = process_snapshot(
        db,
        watch=watch,
        showtime_id=showtime_id,
        showtime=showtime,
        snapshot=AvailabilitySnapshot({"B": [1, 2], "C": [1, 2], "D": [1, 2], "E": [1, 2], "F": [1, 2]}, True),
        is_new_showtime=True,
        notifier=notifier,
    )
    assert [event.event_type for event in first] == ["new_showtime"]
    assert len(notifier.events) == 1

    repeated = process_snapshot(
        db,
        watch=watch,
        showtime_id=showtime_id,
        showtime=showtime,
        snapshot=AvailabilitySnapshot({"B": [1, 2], "C": [1, 2], "D": [1, 2], "E": [1, 2], "F": [1, 2]}, True),
        is_new_showtime=False,
        notifier=notifier,
    )
    assert repeated == []
    assert len(notifier.events) == 1

    opened_a = process_snapshot(
        db,
        watch=watch,
        showtime_id=showtime_id,
        showtime=showtime,
        snapshot=AvailabilitySnapshot({"A": [10, 11], "B": [1, 2], "C": [1, 2], "D": [1, 2], "E": [1, 2], "F": [1, 2]}, True),
        is_new_showtime=False,
        notifier=notifier,
    )
    assert [event.event_type for event in opened_a] == ["rows_unblocked"]
    assert opened_a[0].new_rows == {"A": [10, 11]}
    assert len(notifier.events) == 2

    assert process_snapshot(
        db,
        watch=watch,
        showtime_id=showtime_id,
        showtime=showtime,
        snapshot=AvailabilitySnapshot({"A": [10, 11], "B": [1, 2], "C": [1, 2], "D": [1, 2], "E": [1, 2], "F": [1, 2]}, True),
        is_new_showtime=False,
        notifier=notifier,
    ) == []
    assert len(notifier.events) == 2

    process_snapshot(
        db,
        watch=watch,
        showtime_id=showtime_id,
        showtime=showtime,
        snapshot=AvailabilitySnapshot({}, False),
        is_new_showtime=False,
        notifier=notifier,
    )
    reopened = process_snapshot(
        db,
        watch=watch,
        showtime_id=showtime_id,
        showtime=showtime,
        snapshot=AvailabilitySnapshot({"B": [1, 2], "C": [1, 2]}, True),
        is_new_showtime=False,
        notifier=notifier,
    )
    assert [event.event_type for event in reopened] == ["reopened_showtime"]
    assert len(notifier.events) == 3
    assert db.execute("SELECT COUNT(*) FROM alert_events").fetchone()[0] == 3
