from datetime import date, time

from backend.app.filters import availability_matches, expand_row_filter, showtime_matches
from backend.app.models import Showtime


def sample_showtime() -> Showtime:
    return Showtime(
        provider_show_id="s1",
        movie_title="Test Film",
        theatre_name="PVR Downtown",
        theatre_id="pvr-1",
        screen_name="IMAX Audi 1",
        show_date=date(2026, 12, 15),
        show_time=time(19, 0),
        booking_url="https://example.test/seat",
        fallback_url="https://example.test/movie",
    )


def test_row_ranges_and_matching_seats():
    assert expand_row_filter("B-F") == {"B", "C", "D", "E", "F"}
    assert expand_row_filter("A, C") == {"A", "C"}
    assert availability_matches({"A": [1, 2], "B": [4]}, "A", None, None, 2) == {"A": [1, 2]}
    assert availability_matches({"A": [1, 3]}, "A", None, None, 2) == {}


def test_showtime_metadata_filters():
    showtime = sample_showtime()
    assert showtime_matches(
        showtime,
        date(2026, 12, 15),
        date(2026, 12, 17),
        ["downtown"],
        ["imax"],
        time(18, 0),
        time(20, 0),
        [],
    )
    assert not showtime_matches(
        showtime,
        date(2026, 12, 15),
        date(2026, 12, 17),
        [],
        [],
        time(20, 0),
        None,
        [],
    )
