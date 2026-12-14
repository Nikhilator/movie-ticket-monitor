from backend.app.providers.base import parse_document
from backend.app.providers.bookmyshow import BookMyShowProvider


def test_embedded_json_showtime_and_seat_map_are_normalized():
    html = """
    <html><head><title>Example Film</title></head><body>
    <script type="application/json">
    {"showtimes":[{"id":"s-1","movieTitle":"Example Film","theatreName":"PVR Downtown",
      "theatreId":"pvr-1","screen":"IMAX","showDate":"2026-12-15","showTime":"07:00 PM",
      "available":true,"seatMap":{"B":[2,1],"A":[11,10]},"bookingUrl":"/buytickets/s-1"}]}
    </script></body></html>
    """
    provider = BookMyShowProvider()
    document = parse_document(html, "https://in.bookmyshow.com/movies/example/movies/ET1")
    provider.fetch_document = lambda url: document
    shows = provider.discover_showtimes(document.url)
    assert len(shows) == 1
    assert shows[0].movie_title == "Example Film"
    assert shows[0].show_time.strftime("%H:%M") == "19:00"
    snapshot = provider.fetch_availability(shows[0])
    assert snapshot.rows == {"A": [10, 11], "B": [1, 2]}
    assert snapshot.verified
